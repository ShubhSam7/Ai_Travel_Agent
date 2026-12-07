import asyncio

import pytest
from fastapi.testclient import TestClient

from backend.app import main, planner
from backend.app.models import TripPlan, TripRequest
from backend.app.store import PlanStore


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "store", PlanStore(tmp_path / "app.db"))

    async def fake_plan_trip(req: TripRequest, emit):
        await emit("season", "running", "Checking season")
        await asyncio.sleep(0.05)
        await emit("season", "done", "Ideal (9/10)")
        return TripPlan(request=req, destination="Mussoorie, Uttarakhand"), {"dest": {"name": "Mussoorie"}}

    monkeypatch.setattr(planner, "plan_trip", fake_plan_trip)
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
    assert [e["status"] for e in body["events"]] == ["running", "done"]
    assert [e["i"] for e in body["events"]] == [0, 1]


def test_events_stream_replays_and_ends(client):
    slug = client.post("/api/plans", json={"origin": "Delhi", "destination": "Goa"}).json()["slug"]
    _wait_done(client, slug)
    with client.stream("GET", f"/api/plans/{slug}/events") as r:
        text = "".join(r.iter_text())
    assert text.count("event: progress") == 2
    assert text.rstrip().splitlines()[-2] == "event: done"


def test_unknown_plan_404(client):
    assert client.get("/api/plans/nope00").status_code == 404


def test_suggest_endpoint(client):
    names = [d["name"] for d in client.get("/api/suggest", params={"month": 12, "interests": "beaches"}).json()]
    assert "Goa" in names


def test_invalid_request_rejected(client):
    r = client.post("/api/plans", json={"origin": "Delhi", "start_date": "2027-10-08", "return_date": "2027-10-01"})
    assert r.status_code == 422
