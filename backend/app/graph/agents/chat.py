"""Plan-page chat: answers questions about the plan, looks things up with the same tools the planner uses,
and turns change requests into a patch (RefinePatch) that the API applies right away as a new version of the plan.

`chat_turn` is an async generator of events:
  {"type": "tool", "name", "label"}            a tool is running ("Checking trains…")
  {"type": "token", "text"}                     streamed answer text
  {"type": "proposal", "patch": RefinePatch}    a change the API applies once the answer is done
  {"type": "dna_hint", "kind", "value"}         a lasting preference for the browser's Traveler DNA
  {"type": "done", "content", "proposal"?}      the final answer
"""

from __future__ import annotations

import datetime as dt
import json
import re
import logging
from collections.abc import AsyncIterator
from typing import Any

from backend.app import llm, prompts
from backend.app import money, safety, season_text
from backend.app.digest import plan_digest, section
from backend.app.models import TripPlan
from mcp_servers.common.geocode import geocode
from mcp_servers.geo import logic as geo
from mcp_servers.rail import server as rail
from mcp_servers.research import logic as research
from mcp_servers.stays import logic as stays
from mcp_servers.weather import logic as weather

from .refine import make_patch

log = logging.getLogger("travel.chat")
MAX_ROUNDS = 4
TOOL_RESULT_CHARS = 3000


def _fn(name: str, description: str, props: dict[str, Any], required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": description,
                                              "parameters": {"type": "object", "properties": props, "required": required}}}


S = {"type": "string"}
TOOLS = [
    _fn("plan_section", "Full detail of one part of this plan: 'day 3', 'costs', 'transport', 'group trips', or a stop name.",
        {"name": S}, ["name"]),
    _fn("weather_forecast", "Daily forecast for a place (only the next ~14 days; for later dates use the plan's season data).",
        {"place": S, "days": {"type": "integer"}}, ["place"]),
    _fn("nearby_places", "Sights/activities near a place for an interest (trekking, water, beach, nature, sightseeing, culture, adventure, food).",
        {"place": S, "interest": S}, ["place", "interest"]),
    _fn("find_stays", "Places to stay near a place, optionally of one kind (hotel, hostel, homestay, guest_house, apartment, camp).",
        {"place": S, "kind": S}, ["place"]),
    _fn("trains_between", "Direct trains between two Indian cities with class-wise fares (2016 timetable snapshot).",
        {"origin": S, "destination": S}, ["origin", "destination"]),
    _fn("web_search", "Search the web (operators, opening hours, permits, events, prices). Give the place it is about.",
        {"query": S, "place": S}, ["query", "place"]),
    _fn("propose_change", "The user wants to change the plan. Pass their request as one clear instruction; it is applied "
        "right away as a new version of the plan.", {"instruction": S}, ["instruction"]),
    _fn("remember_preference", "Save a lasting travel preference the user stated, for their future trips.",
        {"kind": {"type": "string", "enum": ["dislike", "transit", "pace", "budget_style"]}, "value": S}, ["kind", "value"]),
]
LABELS = {"plan_section": "Reading the plan", "weather_forecast": "Checking the forecast", "nearby_places": "Looking for places",
          "find_stays": "Looking for stays", "trains_between": "Checking trains", "web_search": "Searching the web",
          "propose_change": "Preparing the change", "remember_preference": "Saving your preference"}


CLAIMS = re.compile(r"\b(i'?ve|i have|i'?ll|now (has|goes|takes|includes|uses)|updated|changed|replaced|switched|swapped|removed|added|"
                    r"kar diya|badal diya|hata diya|jod diya)\b", re.I)
CHANGE = re.compile(r"\b(change|make|add|drop|remove|replace|swap|instead|via|then|extend|shorten|cheaper|skip|switch|move|"
                    r"train|cab|taxi|flight|fly|bus|kar ?do|karo|hata|hatao|badal|badlo|jodo|chahiye|daal|dalo)\b", re.I)
QUESTION = re.compile(r"\?\s*$|^\s*(what|why|how|when|where|which|who|is|are|can|could|should|do|does|kya|kyu|kaise|kab|kaun|kitna)\b", re.I)


SENTENCE = re.compile(r"(?<=[.!?।]\s)(?=\S)|(?<=\n)")
NOW = {"hindi": "। नया प्लान अभी बन रहा है।", "hinglish": ". Naya plan ab ban raha hai."}


def planning_now(summary: str, *said: str) -> str:
    """What is being changed, in the traveller's language (`said`, newest first)."""
    lang = next(filter(None, map(prompts.detect_language, said)), "english")
    return summary.rstrip(". ।") + NOW.get(lang, ". Planning the new version now.")


def claims_change(reply: str) -> bool:
    return bool(CLAIMS.search(reply or ""))


def asks_change(user: str) -> bool:
    return bool(CHANGE.search(user)) and not QUESTION.search(user)


def is_empty(p: Any) -> bool:
    asked = {k: v for k, v in p.request_changes.model_dump(exclude_none=True).items() if v not in ([], "")}
    return not (asked or p.remove_stops or p.route_prefs or p.day_overrides or p.clear)


async def run_tool(plan: TripPlan, name: str, args: dict[str, Any]) -> str:
    if name == "plan_section":
        return section(plan, str(args.get("name", "")))
    if name == "weather_forecast":
        days = await weather.forecast(await geocode(args["place"]), min(int(args.get("days") or 7), 14))
        return json.dumps(days, default=str)
    if name == "nearby_places":
        place = await geocode(args["place"])
        acts = await geo.nearby_attractions(place, 25, [args["interest"]], limit=12, per_interest=12)
        start = plan.request.start_date
        month = start.month if start else next((s.season.month for s in plan.stops if s.season), dt.date.today().month)
        await geo.add_altitudes(acts)
        safety.mark(acts, place.state, month)
        acts = [a for a in acts if a.season_ok]
        return "\n".join(f"{a.name} ({a.category}, {a.distance_km} km)" + (f" <{a.source_url}>" if a.source_url else "") for a in acts) or "Nothing found."
    if name == "find_stays":
        kinds = [args["kind"]] if args.get("kind") else None
        found = await stays.find_stays(await geocode(args["place"]), 5, kinds, False, 10)
        return "\n".join(f"{s.name} ({s.kind.value}" + (f", ₹{s.price_per_night.low_inr:,}–{s.price_per_night.high_inr:,}/night est." if s.price_per_night else "")
                         + ")" for s in found) or "No stays found."
    if name == "trains_between":
        res = await rail.trains_between(args["origin"], args["destination"], limit=6)
        return json.dumps({k: res.get(k) for k in ("trains", "note", "via_railheads") if k in res}, default=str)
    if name == "web_search":
        query, about = args["query"], str(args.get("place") or "").strip()
        names = [s.name for s in plan.stops]
        if not about:  # the place it names, else the one it must be about
            about = next((n for n in [*names, plan.request.origin] if research.mentions(query, n)), names[0] if names else "")
        about = next((n for n in names if research.mentions(n, about)), about)  # the trip's own name for it says the state
        region = next((n.split(",")[1].strip() for n in names if "," in n), "")
        hits = research.about_place(await research.web_search(f"{query} {research.in_region(about)}".strip(), n=6), about, region)
        return "\n".join(f"{h.get('title')} <{h.get('href') or h.get('url')}>: {(h.get('body') or h.get('snippet') or '')[:300]}"
                         for h in hits) or ("No results. Say you found nothing about it. Don't name other places instead unless the plan "
                                            "or a tool says they are open on these dates.")
    return f"Unknown tool {name}"


def _shut(plan: TripPlan) -> list[str]:
    """What must not be suggested on these dates: left out of the plan as unsafe, or snowed in nearby."""
    points = [(s.lat, s.lon) for s in plan.stops]
    return [*(safety.shut_near(points, plan.request.start_date.month) if plan.request.start_date else []),
            *(n for s in plan.stops for n in s.left_out)]


async def chat_turn(plan: TripPlan, history: list[dict[str, str]], user: str, notes: str = "") -> AsyncIterator[dict[str, Any]]:
    """`notes`: what the planner's agents concluded (from the plan's checkpoint), when available."""
    notes = f"\nWhat the planner's agents concluded (use it to explain choices):\n{notes}" if notes else ""
    shut = _shut(plan)
    if shut:
        notes += f"\nClosed, unsafe or not known to be open on these dates; never suggest them or call them open: {', '.join(shut[:30])}."
    said = [m["content"] for m in reversed(history) if m["role"] == "user"][:3]
    messages: list[dict[str, Any]] = [{"role": "system", "content": prompts.CHAT.format(
        digest=plan_digest(plan), notes=notes, language_rule=prompts.reply_language(user, *said))}]
    messages += [{"role": m["role"], "content": m["content"]} for m in history[-10:]]
    messages.append({"role": "user", "content": user})
    proposal, budget, line = None, plan.request.budget_inr, money.budget_line(plan)
    looked_up: list[str] = []  # open places the tools found: fine to suggest
    risky = season_text.checker(plan, looked_up)
    fine = lambda s: not safety.wrongly_open(s, shut) and not risky(s) and not (line and money.mentions_budget(s, budget))  # noqa: E731
    for rnd in range(MAX_ROUNDS):
        final_round = rnd == MAX_ROUNDS - 1
        message: dict[str, Any] = {}
        calls: list[dict] = []
        held = ""  # a sentence is shown once it is whole and fit to stand behind
        async for ev in llm.stream("chat", messages, tools=None if final_round else TOOLS, temperature=0.4, max_tokens=900):
            if ev["type"] == "token":
                *whole, held = SENTENCE.split(held + ev["text"])
                for sentence in whole:
                    if fine(sentence):
                        yield {"type": "token", "text": sentence}
            else:
                message, calls = ev["message"], ev["tool_calls"]
        if held and fine(held):
            yield {"type": "token", "text": held}
        if not calls:
            content = message.get("content", "")
            if proposal is None and (claims_change(content) or asks_change(user)):
                # The model answered as if the plan had changed (or ignored a change request) without calling
                # propose_change. Words don't change a trip: make the change properly, or say plainly that we didn't.
                try:
                    patch = await make_patch(plan, user, said=user)
                except Exception as e:  # noqa: BLE001
                    log.warning("fallback patch failed: %s", e)
                    patch = None
                if patch is not None and not is_empty(patch):
                    proposal = patch.model_dump(mode="json")
                    yield {"type": "proposal", "patch": proposal}
                    yield {"type": "done", "content": planning_now(patch.summary, user, *said), "proposal": proposal}
                    return
                if claims_change(content):
                    content = "I haven't changed the plan: I couldn't turn that into a change. Could you say it another way?"
            content = money.keep_sentences(content, lambda s: not safety.wrongly_open(s, shut))
            in_season = money.keep_sentences(content, lambda s: not risky(s))
            if in_season != content and (why := season_text.season_line(plan)):
                in_season = f"{in_season}{chr(10) * 2 if in_season else ''}{why}"
            content = in_season
            if line and money.mentions_budget(content, budget):
                content = money.with_verdict(content, line, budget)
            if not content.strip():  # the model said nothing we can stand behind
                content = "I don't have a reliable answer to that. Could you ask it another way?"
            yield {"type": "done", "content": content}
            return
        messages.append(message)
        for call in calls:
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            yield {"type": "tool", "name": name, "label": LABELS.get(name, name)}
            try:
                if name == "propose_change":
                    patch = await make_patch(plan, str(args.get("instruction") or user), said=user)
                    proposal = patch.model_dump(mode="json")
                    yield {"type": "proposal", "patch": proposal}
                    result = "Accepted."
                elif name == "remember_preference":
                    kind, value = str(args.get("kind") or "dislike"), str(args.get("value") or "").strip()[:80]
                    if value:
                        yield {"type": "dna_hint", "kind": kind, "value": value}
                    result = "Saved: their future plans will take this into account." if value else "Nothing to save."
                else:
                    result = await run_tool(plan, name, args)
                    if name == "nearby_places":  # only what is open on these dates
                        looked_up += re.findall(r"^(.+?) \(", result, re.M)
            except Exception as e:
                log.warning("chat tool %s failed: %s", name, e)
                result = f"Tool failed: {str(e)[:200]}"
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": result[:TOOL_RESULT_CHARS]})
        if proposal:  # the new trip isn't planned or priced yet, so the model gets no say about it
            yield {"type": "done", "content": planning_now(proposal["summary"], user, *said), "proposal": proposal}
            return
