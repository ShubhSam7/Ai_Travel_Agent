from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from mcp_servers.common import ola, photos
from mcp_servers.common.geocode import geocode, haversine_km
from mcp_servers.research import logic as research

from . import gateways, ideas, llm, places, planner, tiles
from . import atlas as atlas_data
from .config import get_settings
from .graph.agents import chat as chat_agent
from .graph.agents import intake as intake_agent
from .graph.agents import refine as refine_agent
from .graph import memory
from .graph.agents.research import load_results
from .models import ChatMessage, RefinePatch, TripPlan, TripRequest, TripRequestDraft
from .store import PlanStore

log = logging.getLogger("travel")
_s = get_settings()
STATE_DIR = Path(_s.app_db_path).parent if _s.app_db_path else Path(__file__).resolve().parents[2] / "data"
REPLAN_TIMEOUT_S = 240


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """One checkpointer for the app's lifetime (WAL + busy timeout), on the same volume as app.db."""
    try:
        await memory.open_checkpointer(STATE_DIR / "agent_checkpoints.sqlite")
    except Exception:  # memory is a bonus: plans still work without it
        log.exception("agent checkpoints unavailable")
    yield
    await memory.close_checkpointer()


app = FastAPI(title="AI Travel Agent", version="0.3.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip().rstrip("/") for o in _s.cors_origins.split(",") if o.strip()],
    # any local dev port, plus CORS_ORIGIN_REGEX (e.g. Vercel preview links) when set
    allow_origin_regex="|".join(f"(?:{p})" for p in
                                (r"http://(localhost|127\.0\.0\.1):\d+", _s.cors_origin_regex) if p),
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(tiles.router)

store = PlanStore(Path(_s.app_db_path) if _s.app_db_path
                  else Path(__file__).resolve().parents[2] / "data" / "app.db")
_tasks: set[asyncio.Task] = set()  # keep references so background tasks aren't garbage-collected


@app.get("/health")
async def health() -> dict:
    s = get_settings()
    return {
        "status": "ok",
        "planner": "langgraph" + (" + llm" if llm.available() else " (no LLM key: AI summary, intake and chat are off)"),
        "llm": {"enabled": llm.available(), "groq": bool(s.groq_api_key), "gemini": bool(s.gemini_api_key),
                "chat_model": s.chat_model or "reasoner", "extractor": bool(s.extractor_base_url)},
        "social": {"scrapecreators": bool(s.scrapecreators_api_key), "credits_remaining": await research.credits(),
                   "reddit_search": "serpapi" if s.serpapi_api_key else "duckduckgo"},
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


async def _run(slug: str, req: TripRequest, **refine: Any) -> None:
    async def emit(step: str, status: str, message: str, label: str | None = None) -> None:
        await store.add_event(slug, {"step": step, "status": status, "message": message, "label": label or step})

    async def think(entry: dict[str, Any]) -> None:
        await store.add_event(slug, thought_event(entry))

    try:
        plan, extras = await planner.plan_trip(req, emit, think=think, thread_id=slug, **refine)
        await store.finish(slug, plan.model_dump(mode="json"), extras)
    except Exception as e:
        log.exception("plan %s failed", slug)
        await store.finish(slug, None, None, error=str(e)[:300])


def thought_event(entry: dict[str, Any]) -> dict[str, Any]:
    """An agent's reasoning step as a stored event. It keeps the progress fields (step/status/message/label) so
    older clients that only know progress events can skip it by its step key."""
    agent = entry.get("agent", "brain")
    return {"type": "critic_check" if agent == "critic" else "agent_thought", "agent": agent,
            "step": "__thought__", "status": "done", "message": entry.get("thought", ""), "label": agent,
            **({"verdict": entry["verdict"]} if entry.get("verdict") else {})}


def _start(slug: str, req: TripRequest, **refine: Any) -> None:
    task = asyncio.create_task(_run(slug, req, **refine))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


@app.get("/api/places/resolve")
async def resolve_place(q: str = Query(min_length=2, max_length=120),
                        near: list[str] = Query(default_factory=list, max_length=10)) -> dict:
    """Where a typed place is, for the planner's live route preview and inline checks as you type.
    `near`: the trip's other places, as context for fixing typos. 404 with "did you mean" suggestions."""
    try:
        p, used = await places.resolve(q, near)
    except ValueError:
        raise HTTPException(404, {"message": f"We couldn't find '{q}' on the map.",
                                  "suggestions": await places.suggestions(q)}) from None
    return {"query": q, "name": p.title, "state": p.state, "lat": p.lat, "lon": p.lon,
            "corrected": used if used != q else None}


@app.get("/api/places/near")
async def place_near(lat: float = Query(ge=6, le=38), lon: float = Query(ge=68, le=98)) -> dict:
    """The town at a location the traveller chose to share ("Use my location"), for the starting city."""
    if not (hit := await ola.reverse(lat, lon)):
        raise HTTPException(404, "We couldn't work out your town. Type your city instead.")
    return hit


@app.get("/api/gateways")
async def gateways_near(place: str = Query(min_length=2, max_length=120)) -> list[dict]:
    """Big cities near a smaller town where long trips often connect better. Empty for a big city."""
    try:
        p, _ = await places.resolve(place)
    except ValueError:
        return []
    return gateways.around(p)


@app.get("/api/photos")
async def place_photo(place: str = Query(min_length=2, max_length=160)) -> dict:
    """{"photo": {src, title, by, license, page} | null}: a freely licensed photo of the place, with its credit."""
    return {"photo": await photos.photo(place)}


@app.get("/api/plans/{slug}/atlas")
async def plan_atlas(slug: str) -> dict:
    """Coordinates and road lines of the routes the plan uses, for the 3D atlas."""
    plan = _done_plan(slug)
    return await atlas_data.atlas(plan, ((store.get(slug) or {}).get("extras") or {}).get("origin"))


async def _check_places(req: TripRequest) -> None:
    """Find every place before planning starts, so a name we can't place is caught on the form
    (with "did you mean" suggestions) instead of failing a plan halfway. Places are resolved together,
    so a typo or a same-named village in the wrong state is fixed using the rest of the trip; fixed
    spellings are written back into `req` so the planner uses them. Lookups are cached."""
    stops = req.stop_list()
    resolved = await places.resolve_trip([req.origin, *(s.place for s in stops)])
    unknown = []
    for i, (used, p) in enumerate(resolved):
        typed = req.origin if i == 0 else stops[i - 1].place
        if p is None:
            unknown.append({"field": "origin" if i == 0 else "stop", "index": None if i == 0 else i - 1,
                            "place": typed, "suggestions": await places.suggestions(typed)})
        elif used != typed:  # the LLM's spelling found it: plan with that
            if i == 0:
                req.origin = used
            elif req.stops:
                req.stops[i - 1].place = used
            else:
                req.destination = used
    if unknown:
        listed = ", ".join(f"'{u['place']}'" for u in unknown)
        raise HTTPException(422, {"message": f"We couldn't find {listed} on the map. Pick a suggestion or fix the spelling.",
                                  "unknown": unknown})


@app.post("/api/plans")
async def create_plan(req: TripRequest) -> dict:
    await _check_places(req)
    slug = store.create(req.model_dump(mode="json"))
    _start(slug, req)
    return {"slug": slug}


# ---------------------------------------------------------------- LLM: intake, chat, refine

def _need_llm() -> None:
    if not llm.available():
        raise HTTPException(503, "AI is switched off on this server (no GROQ_API_KEY / GEMINI_API_KEY). Use the form instead.")


class IntakeBody(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=30)
    draft: TripRequestDraft | None = None


@app.post("/api/intake")
async def intake(body: IntakeBody) -> dict:
    """Free text (English / Hindi / Hinglish) → trip draft + follow-up questions. Stateless: send the whole conversation."""
    _need_llm()
    try:
        res = await intake_agent.intake(body.messages, body.draft)
    except Exception as e:
        log.exception("intake failed")
        raise HTTPException(502, f"The AI couldn't read that just now ({str(e)[:120]}). Try again or use the form.") from e
    # Stops the AI extracted without a state get one ("Jibhi" -> "Jibhi, Kullu, Himachal Pradesh"), with the
    # trip's other places as context, so the form and the planner look up the right place.
    d = res.request
    bare = [s.place for s in d.stops if s.place and "," not in s.place]
    if bare:
        fixed = await places.normalize_places(bare, [d.origin or "", *(s.place for s in d.stops)])
        for s in d.stops:
            s.place = fixed.get(s.place, s.place)
    return res.model_dump(mode="json")


def _done_plan(slug: str) -> TripPlan:
    rec = store.get(slug)
    if not rec:
        raise HTTPException(404, "Plan not found")
    if rec["status"] != "done" or not rec["plan"]:
        raise HTTPException(409, "This plan isn't finished yet")
    return TripPlan.model_validate(rec["plan"])


@app.get("/api/plans/{slug}/chat")
async def chat_history(slug: str) -> list[dict]:
    if not store.get(slug):
        raise HTTPException(404, "Plan not found")
    return store.chat(slug)


class ChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str, ensure_ascii=False)}\n\n"


def _new_version(slug: str, plan: TripPlan, patch: RefinePatch) -> tuple[str, TripRequest]:
    """Start planning a new version of `slug` with the patch applied; unchanged tool results are reused."""
    new_req = refine_agent.apply_patch(plan.request, patch)
    new_slug = store.create(new_req.model_dump(mode="json"), parent=slug)
    _start(new_slug, new_req, prev_results=load_results(store.results(slug)), parent=slug,
           day_overrides=patch.day_overrides)
    return new_slug, new_req


async def _follow_replan(new_slug: str, queue: asyncio.Queue) -> AsyncIterator[str]:
    """Forward the new version's agent thoughts, then the finished plan (or the failure)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + REPLAN_TIMEOUT_S
    while loop.time() < deadline:
        try:
            msg = await asyncio.wait_for(queue.get(), timeout=15)
        except TimeoutError:
            yield ": keep-alive\n\n"
            continue
        if msg["type"] == "progress":
            if msg.get("kind") in ("agent_thought", "critic_check"):
                yield _sse(msg["kind"], {k: v for k, v in msg.items() if k not in ("type", "kind")})
            continue
        rec = _public(store.get(new_slug) or {})
        if msg["type"] == "done" and rec.get("plan"):
            store.add_chat(new_slug, "assistant", ideas.outcome(TripPlan.model_validate(rec["plan"])))
            yield _sse("plan_updated", {"slug": new_slug, "parent": rec.get("parent"), "plan": rec["plan"]})
        else:
            yield _sse("error", {"error": f"The new version couldn't be planned ({(msg.get('error') or 'unknown')[:160]}).",
                                 "slug": new_slug})
        return
    yield _sse("error", {"error": "The new version is still being planned. Open /p/" + new_slug + " in a minute.", "slug": new_slug})


@app.post("/api/plans/{slug}/chat")
async def chat(slug: str, body: ChatBody) -> StreamingResponse:
    """One chat turn as server-sent events: tool, token, dna_hint, proposal, done; then, when the user asked for a
    change, the re-plan: replanning, agent_thought / critic_check, and plan_updated {slug, plan} (or error).
    The change is a new version (new slug, parent = this one), so links already shared never change."""
    _need_llm()
    plan = _done_plan(slug)
    history = store.chat(slug)

    async def stream():
        store.add_chat(slug, "user", body.message)
        notes = memory.agent_notes(await memory.recall(slug))
        patch: RefinePatch | None = None
        hints: list[dict[str, Any]] = []
        try:
            async for ev in chat_agent.chat_turn(plan, history, body.message, notes):
                if ev["type"] == "proposal":
                    patch = RefinePatch.model_validate(ev["patch"])
                if ev["type"] == "dna_hint":
                    hints.append(ev)
                if ev["type"] == "done":
                    ev = {k: v for k, v in ev.items() if k != "proposal"}
                    store.add_chat(slug, "assistant", ev["content"],
                                   {"applied": patch.model_dump(mode="json")} if patch else None)
                yield _sse(ev["type"], ev)
        except Exception as e:
            log.exception("chat failed for %s", slug)
            yield _sse("error", {"error": f"The AI couldn't answer just now ({str(e)[:120]}). Try again in a minute."})
            return
        if patch is None:
            return
        try:
            new_req = refine_agent.learn(refine_agent.apply_patch(plan.request, patch), hints)
        except ValueError as e:
            yield _sse("error", {"error": f"That change doesn't make a valid trip: {str(e)[:200]}"})
            return
        new_slug = store.create(new_req.model_dump(mode="json"), parent=slug)
        store.copy_chat(slug, new_slug)  # the conversation continues on the new version
        queue = store.subscribe(new_slug)  # before starting, so no event slips past
        try:
            _start(new_slug, new_req, prev_results=load_results(store.results(slug)), parent=slug,
                   day_overrides=patch.day_overrides)
            yield _sse("replanning", {"slug": new_slug, "summary": patch.summary})
            async for chunk in _follow_replan(new_slug, queue):
                yield chunk
        finally:
            store.unsubscribe(new_slug, queue)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class RefineBody(BaseModel):
    instruction: str | None = Field(None, max_length=500)
    patch: RefinePatch | None = None  # a proposal from the chat; else the instruction is turned into one


@app.post("/api/plans/{slug}/refine")
async def refine(slug: str, body: RefineBody) -> dict:
    """A new version of the plan with the change applied. Unchanged tool results are reused, so it's fast."""
    plan = _done_plan(slug)
    if body.patch is None:
        if not body.instruction:
            raise HTTPException(422, "Give an instruction or a patch")
        _need_llm()
        try:
            body.patch = await refine_agent.make_patch(plan, body.instruction)
        except Exception as e:
            raise HTTPException(502, f"The AI couldn't work out that change ({str(e)[:120]})") from e
    try:
        new_slug, _ = _new_version(slug, plan, body.patch)
    except ValueError as e:
        raise HTTPException(422, f"That change doesn't make a valid trip: {str(e)[:200]}") from e
    return {"slug": new_slug, "summary": body.patch.summary}


def _public(rec: dict[str, Any]) -> dict[str, Any]:
    """A plan as anyone with its link may see it: without the planner's saved personal preferences."""
    for req in (rec.get("request"), (rec.get("plan") or {}).get("request")):
        if req:
            req.pop("traveler_dna", None)
    return rec


@app.get("/api/plans/{slug}")
async def get_plan(slug: str) -> dict:
    p = store.get(slug)
    if not p:
        raise HTTPException(404, "Plan not found")
    return _public(p)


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
                yield sse(e.get("type", "progress"), e)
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
                    yield sse(msg.get("kind", "progress"), {k: v for k, v in msg.items() if k not in ("type", "kind")})
                else:
                    yield sse(msg["type"], {"error": msg.get("error")})
                    return
        finally:
            store.unsubscribe(slug, queue)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
