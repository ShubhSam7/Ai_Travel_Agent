import sqlite3

import pytest

from mcp_servers.common.geocode import Place
from mcp_servers.rail import logic


@pytest.fixture
def src(tmp_path):
    """Tiny hand-made timetable: Delhi → Ghaziabad → (pass-through) → Dehradun."""
    db = sqlite3.connect(tmp_path / "rail.db")
    db.executescript("""
        CREATE TABLE stations (code TEXT PRIMARY KEY, name TEXT, state TEXT, lat REAL, lon REAL);
        CREATE TABLE trains (number TEXT PRIMARY KEY, name TEXT, type TEXT, from_code TEXT, to_code TEXT,
                             distance_km REAL, duration_min INTEGER, classes TEXT);
        CREATE TABLE stops (train_number TEXT, seq INTEGER, station_code TEXT, day INTEGER,
                            arr_min INTEGER, dep_min INTEGER, is_halt INTEGER, PRIMARY KEY (train_number, seq));
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        INSERT INTO meta VALUES ('data_as_of', '2016-08');
        INSERT INTO stations VALUES ('NDLS','NEW DELHI','Delhi',28.64,77.22),('GZB','GHAZIABAD','UP',28.65,77.43),
                                    ('PASS','PASSING','UP',29.5,77.7),('DDN','DEHRADUN','Uttarakhand',30.31,78.03);
        INSERT INTO trains VALUES ('12017','Shatabdi','SHT','NDLS','DDN',302,310,'1A,CC'),
                                  ('19019','Overnight Exp','EXP','GZB','DDN',250,600,'SL,3A');
        INSERT INTO stops VALUES
          ('12017',0,'NDLS',1,NULL,450,1),('12017',1,'GZB',1,480,482,1),('12017',2,'PASS',1,600,600,0),('12017',3,'DDN',1,760,NULL,1),
          ('19019',0,'GZB',1,NULL,1380,1),('19019',1,'DDN',2,540,NULL,1);
    """)
    db.commit()
    return logic.RailSource(tmp_path / "rail.db")


def test_trains_between_handles_overnight_and_dedups(src):
    rows = src.trains_between(["NDLS", "GZB"], ["DDN"])
    assert [r["num"] for r in rows] == ["12017", "19019"]
    assert rows[0]["from_code"] == "NDLS"  # boards at the train's earliest stop in the city, not GZB
    assert rows[0]["duration_min"] == 760 - 450
    assert rows[1]["duration_min"] == 1440 + 540 - 1380


def test_cannot_board_at_pass_through(src):
    assert src.trains_between(["PASS"], ["DDN"]) == []


def test_near_and_search(src):
    delhi = Place("New Delhi", 28.63, 77.21, "Delhi", "IN")
    near = src.near(delhi, 30, min_trains=1)
    assert near[0].code in {"NDLS", "GZB"} and all(s.code != "DDN" for s in near)
    assert src.search("dehra")[0].code == "DDN"


def test_to_legs_fares_and_notes(src):
    legs = logic.to_legs(src, src.trains_between(["GZB"], ["DDN"]))
    by_num = {l["operator"].split()[0]: l for l in legs}
    shatabdi, overnight = by_num["12017"], by_num["19019"]
    assert list(shatabdi["fare_by_class"]) == ["CC", "1A"]
    assert "(+1 day)" in overnight["notes"] and "2016-08" in overnight["notes"]
    assert overnight["cost"] == overnight["fare_by_class"]["SL"]  # cheapest class headline


def test_looks_like_code():
    assert logic.looks_like_code("NDLS") and not logic.looks_like_code("Delhi")


# ---------------------------------------------------------------- one change at a big junction

def _row(num, frm, to, dep_h, dur_h, days=None):
    return {"num": num, "name": f"Train {num}", "classes": "SL,3A", "from_code": frm, "to_code": to,
            "d1": 1, "dep": dep_h * 60, "d2": 1 + (dep_h + dur_h) // 24, "arr": ((dep_h + dur_h) % 24) * 60,
            "duration_min": dur_h * 60, **({"board_days": days} if days else {})}


async def test_via_hubs_pairs_trains_with_a_comfortable_wait(monkeypatch):
    import datetime as dt

    from mcp_servers.rail import server

    async def hub_trains(from_st, from_live, to_st, to_live, on):
        if to_st.code == "FKG":  # second train, from the hub: one leaves too soon, one fits, one runs Mondays only
            return [_row("2", from_st.code, "FKG", 16, 38), _row("3", from_st.code, "FKG", 18, 38, ["sun"]),
                    _row("4", from_st.code, "FKG", 19, 38, ["mon"])]
        return [_row("1", "LAR", to_st.code, 8, 7)]  # arrives 15:00

    monkeypatch.setattr(server, "_hub_trains", hub_trains)
    a, b = [server.src().get("LAR")], [server.src().get("FKG")]
    out = await server._via_hubs(a, b, None, dt.date(2027, 1, 3))  # a Sunday
    assert out and out[0]["wait_min"] == 180 and not out[0]["long_wait"]
    assert [l["operator"].split()[0] for l in out[0]["trains"]] == ["1", "3"]  # 16:00 is only 1 h; Monday train skipped
    assert all(o["trains"][1]["operator"].split()[0] != "4" for o in out)


async def test_via_hubs_not_for_short_trips():
    from mcp_servers.rail import server

    assert await server._via_hubs([server.src().get("NDLS")], [server.src().get("UMB")], None, None) == []
