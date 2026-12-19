import asyncio

import pytest
from fastapi.testclient import TestClient

from backend.app import main, planner
from backend.app.models import TripPlan, TripRequest
from backend.app.store import PlanStore
from mcp_servers.common.geocode import Place


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "store", PlanStore(tmp_path / "app.db"))

    async def fake_plan_trip(req: TripRequest, emit, think=None, **_):
        await emit("season", "running", "Checking season")
        if think:
            await think({"agent": "brain", "thought": "Quiet hills, slow pace."})
        await asyncio.sleep(0.05)
        await emit("season", "done", "Ideal (9/10)")
        if think:
            await think({"agent": "critic", "thought": "All checks pass.", "verdict": "approved"})
        return TripPlan(request=req, destination="Mussoorie, Uttarakhand"), {"dest": {"name": "Mussoorie"}}

    monkeypatch.setattr(planner, "plan_trip", fake_plan_trip)

    async def fake_geocode(name):  # places are checked before planning; "Atlantis" doesn't exist
        if name.startswith("Atlantis"):
            raise ValueError(f"Could not find a place called {name!r}")
        return Place(name, 28.6, 77.2, "Delhi", "IN")

    async def fake_suggestions(name):
        return ["Atlanta Nagar, Kerala"]

    monkeypatch.setattr(main.places, "geocode", fake_geocode)
    monkeypatch.setattr(main.places, "suggestions", fake_suggestions)
    with TestClient(main.app) as c:
        yield c


def _wait_done(client, slug):
    for _ in range(100):
        body = client.get(f"/api/plans/{slug}").json()
        if body["status"] != "running":
            return body
        asyncio.run(asyncio.sleep(0.02))
    raise AssertionError("plan never finished")


def test_create_and_fetch_plan(client):
    r = client.post("/api/plans", json={"origin": "Delhi", "destination": "Mussoorie", "days": 3, "travelers": 2})
    slug = r.json()["slug"]
    assert len(slug) == 6
    body = _wait_done(client, slug)
    assert body["status"] == "done"
    assert body["plan"]["destination"] == "Mussoorie, Uttarakhand"
    progress = [e for e in body["events"] if e["step"] != "__thought__"]
    assert [e["status"] for e in progress] == ["running", "done"]
    assert [e["i"] for e in body["events"]] == [0, 1, 2, 3]
    thoughts = [e for e in body["events"] if e["step"] == "__thought__"]
    assert [(e["type"], e["agent"]) for e in thoughts] == [("agent_thought", "brain"), ("critic_check", "critic")]
    assert thoughts[1]["verdict"] == "approved" and thoughts[0]["message"] == "Quiet hills, slow pace."


def test_events_stream_replays_and_ends(client):
    slug = client.post("/api/plans", json={"origin": "Delhi", "destination": "Goa"}).json()["slug"]
    _wait_done(client, slug)
    with client.stream("GET", f"/api/plans/{slug}/events") as r:
        text = "".join(r.iter_text())
    assert text.count("event: progress") == 2
    assert text.count("event: agent_thought") == 1 and text.count("event: critic_check") == 1
    assert text.rstrip().splitlines()[-2] == "event: done"


def test_unknown_plan_404(client):
    assert client.get("/api/plans/nope00").status_code == 404


def test_suggest_endpoint(client):
    names = [d["name"] for d in client.get("/api/suggest", params={"month": 12, "interests": "beaches"}).json()]
    assert "Goa" in names


def test_invalid_request_rejected(client):
    r = client.post("/api/plans", json={"origin": "Delhi", "start_date": "2027-10-08", "return_date": "2027-10-01"})
    assert r.status_code == 422


def test_unknown_place_is_refused_before_planning_with_suggestions(client):
    r = client.post("/api/plans", json={"origin": "Delhi", "stops": [{"place": "Goa"}, {"place": "Atlantis"}]})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert "'Atlantis'" in detail["message"]
    assert detail["unknown"] == [{"field": "stop", "index": 1, "place": "Atlantis", "suggestions": ["Atlanta Nagar, Kerala"]}]
    assert main.store.db.execute("SELECT count(*) FROM plans").fetchone()[0] == 0  # nothing started


def test_resolve_place_for_live_preview(client):
    ok = client.get("/api/places/resolve", params={"q": "Goa"})
    assert ok.status_code == 200 and ok.json()["state"] == "Delhi" and "lat" in ok.json()
    missing = client.get("/api/places/resolve", params={"q": "Atlantis"})
    assert missing.status_code == 404 and missing.json()["detail"]["suggestions"] == ["Atlanta Nagar, Kerala"]


async def test_live_thought_events_keep_their_kind(tmp_path):
    store = PlanStore(tmp_path / "app.db")
    slug = store.create({"origin": "Delhi", "destination": "Goa"})
    q = store.subscribe(slug)
    await store.add_event(slug, main.thought_event({"agent": "scout", "thought": "Kheerganga is closed in Feb"}))
    msg = q.get_nowait()
    assert msg["type"] == "progress" and msg["kind"] == "agent_thought" and msg["agent"] == "scout"
