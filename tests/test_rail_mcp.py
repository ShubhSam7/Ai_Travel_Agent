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
