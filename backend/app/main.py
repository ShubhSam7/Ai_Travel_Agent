from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from mcp_servers.common.geocode import geocode, haversine_km
from mcp_servers.research import logic as research

from . import planner
from .config import get_settings
from .models import TripRequest
from .store import PlanStore

log = logging.getLogger("travel")
app = FastAPI(title="AI Travel Agent", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",  # any local dev port
    allow_methods=["*"],
    allow_headers=["*"],
)

store = PlanStore(Path(__file__).resolve().parents[2] / "data" / "app.db")
_tasks: set[asyncio.Task] = set()  # keep references so background tasks aren't garbage-collected


@app.get("/health")
async def health() -> dict:
    s = get_settings()
    return {
        "status": "ok",
        "planner": "rule-based (LLM agents arrive in phase 3)",
        "llm": {"groq": bool(s.groq_api_key), "gemini": bool(s.gemini_api_key), "extractor": bool(s.extractor_base_url)},
        "social": {"scrapecreators": bool(s.scrapecreators_api_key), "credits_remaining": await research.credits(),
                   "reddit_official_api": bool(s.reddit_client_id and s.reddit_client_secret)},
    }


class OrderRequest(BaseModel):
    origin: str
    stops: list[str]


@app.post("/api/order")
async def suggest_order(body: OrderRequest) -> dict:
    """Best visiting order for multi-stop trips (shortest straight-line loop from and back to origin)."""
    if not 2 <= len(body.stops) <= 8:
        raise HTTPException(422, "Give 2–8 stops")
    try:
        origin, *places = await asyncio.gather(geocode(body.origin), *(geocode(s) for s in body.stops))
    except ValueError as e:
        raise HTTPException(422, str(e)) from e

    def loop_km(order: list[int]) -> float:
        pts = [origin, *[places[i] for i in order], origin]
        return sum(haversine_km(a.lat, a.lon, b.lat, b.lon) for a, b in zip(pts, pts[1:]))

    order = planner.best_order(origin, places)
    before, after = loop_km(list(range(len(places)))), loop_km(order)
    return {"order": [body.stops[i] for i in order], "km_before": round(before), "km_after": round(after),
            "saved_km": round(before - after)}


@app.get("/api/suggest")
async def suggest(month: int = Query(ge=1, le=12), interests: str = "", budget_per_day: int | None = None) -> list[dict]:
    wanted = [i for i in interests.split(",") if i.strip()]
    return planner.suggest_destinations(month, wanted, budget_per_day, top=6)


async def _run(slug: str, req: TripRequest) -> None:
    async def emit(step: str, status: str, message: str, label: str | None = None) -> None:
        await store.add_event(slug, {"step": step, "status": status, "message": message, "label": label or step})

    try:
        plan, extras = await planner.plan_trip(req, emit)
        await store.finish(slug, plan.model_dump(mode="json"), extras)
    except Exception as e:
        log.exception("plan %s failed", slug)
        await store.finish(slug, None, None, error=str(e)[:300])


@app.post("/api/plans")
async def create_plan(req: TripRequest) -> dict:
    slug = store.create(req.model_dump(mode="json"))
    task = asyncio.create_task(_run(slug, req))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"slug": slug}


@app.get("/api/plans/{slug}")
async def get_plan(slug: str) -> dict:
    p = store.get(slug)
    if not p:
        raise HTTPException(404, "Plan not found")
    return p


@app.get("/api/plans/{slug}/events")
async def plan_events(slug: str, request: Request) -> StreamingResponse:
    """Server-sent events: replays progress so far, then streams live until the plan finishes."""
    if not store.get(slug):
        raise HTTPException(404, "Plan not found")
    queue = store.subscribe(slug)  # subscribe before reading history so nothing slips between

    def sse(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"

    async def stream():
        try:
            snapshot = store.get(slug)
            for e in snapshot["events"]:
                yield sse("progress", e)
            if snapshot["status"] != "running":
                yield sse(snapshot["status"], {"error": snapshot["error"]})
                return
            last_i = len(snapshot["events"]) - 1
            while not await request.is_disconnected():
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if msg["type"] == "progress":
                    if msg["i"] <= last_i:  # already replayed from the snapshot
                        continue
                    last_i = msg["i"]
                    yield sse("progress", {k: v for k, v in msg.items() if k != "type"})
                else:
                    yield sse(msg["type"], {"error": msg.get("error")})
                    return
        finally:
            store.unsubscribe(slug, queue)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
