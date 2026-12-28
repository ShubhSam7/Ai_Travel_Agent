"""Compact text views of a TripPlan for LLM prompts.

The full plan JSON is 30–80 kB; Groq's free tier allows ~12k tokens a minute. The digest keeps
what the narrator/chat/refine need to reason (and to cite) in a few thousand characters.
"""

from __future__ import annotations

from backend.app import money, season_text
from backend.app.models import CostBand, RouteOption, StopPlan, TripPlan, TripRequest


def _inr(c: CostBand | None) -> str:
    return f"₹{c.low_inr:,}–{c.high_inr:,}" if c else "?"


def _short(name: str) -> str:
    return name.split(",")[0]


def _route(o: RouteOption, travelers: int) -> str:
    mins = o.duration_min  # door to door, waits included
    legs = " + ".join(f"{l.mode.value}" + (f" {l.operator}" if l.operator else "") for l in o.legs)
    cost = o.group_cost or o.total_cost
    return f"{o.label}: {legs} · {_inr(cost)} for {travelers}" + (f" · ~{mins // 60}h{mins % 60:02d}m" if mins else "")\
        + (f" · VIA {o.via}: {o.note}" if o.via else "")


def request_line(req: TripRequest) -> str:
    stops = ", ".join(f"{s.place}" + (f" ({s.nights}n)" if s.nights is not None else "") for s in req.stop_list())
    parts = [f"from {req.origin}", f"to {stops or '(no destination yet)'}"]
    if req.start_date:
        parts.append(f"starting {req.start_date.isoformat()}")
    if req.days:
        parts.append(f"{req.days} days")
    parts.append(f"{req.travelers} traveller(s)")
    if req.budget_inr:
        parts.append(f"budget ₹{req.budget_inr:,} total")
    if req.interests:
        parts.append("interests: " + ", ".join(req.interests))
    parts.append(f"pace: {req.pace.value}")
    return "; ".join(parts)


def stop_digest(st: StopPlan, n_acts: int = 10, n_insights: int = 5) -> str:
    out = [f"## {st.name} — {st.nights} night(s)" + (f", arrive {st.arrive.isoformat()}" if st.arrive else "")]
    if st.season:
        out.append(f"Season: {st.season.label} ({st.season.score}/10)" + (f" — {'; '.join(st.season.reasons[:2])}" if st.season.reasons else "")
                   + (f"; avg {st.season.avg_min_c:.0f}–{st.season.avg_max_c:.0f}°C, rain {st.season.avg_rain_mm:.0f} mm"
                      if st.season.avg_max_c is not None and st.season.avg_min_c is not None and st.season.avg_rain_mm is not None else ""))
    pick = next((s for s in st.stays if s.name == st.stay_pick), None)
    if pick:
        out.append(f"Chosen stay: {pick.name} ({pick.kind.value}, {_inr(pick.price_per_night)}/night)")
    others = [s for s in st.stays if s.name != st.stay_pick][:4]
    if others:
        out.append("Other stays: " + "; ".join(f"{s.name} ({s.kind.value}, {_inr(s.price_per_night)})" for s in others))
    if st.activities:
        out.append("Places: " + "; ".join(
            f"{a.name} [{a.category}" + (f", {a.distance_km} km" if a.distance_km is not None else "")
            + ("" if a.season_ok else ", likely closed") + "]"
            for a in st.activities[:n_acts]))
    if st.metro and st.metro.has_metro:
        out.append(f"Metro: {', '.join(st.metro.systems) or 'yes'}")
    for i in st.insights[:n_insights]:
        out.append(f"- {i.type.value} ({i.source or 'web'}): {i.text[:220]}" + (f" <{i.source_url}>" if i.source_url else ""))
    return "\n".join(out)


def plan_digest(plan: TripPlan, max_chars: int = 6000) -> str:
    req = plan.request
    out = [f"# Trip: {request_line(req)}"]
    if plan.total_cost:
        out.append(f"Estimated total: typical ₹{plan.total_inr:,} (range {_inr(plan.total_cost)}) — "
                   + ", ".join(f"{k} {_inr(v)}" for k, v in plan.cost_breakdown.items()))
        if line := money.budget_line(plan):
            out.append(line)
    for leg in plan.legs:
        head = f"Leg {_short(leg.from_name)} → {_short(leg.to_name)}" + (f" on {leg.date.isoformat()}" if leg.date else "")
        if leg.arrive_day is not None:
            head += f", leaves {leg.depart_time} on Day {leg.depart_day + 1}, ARRIVES {leg.arrive_time} on Day {leg.arrive_day + 1}"
        out.append(head + ": " + (" | ".join(("[IN THE PLAN] " if o is leg.pick else "") + _route(o, req.travelers) for o in leg.options[:4]) or "no route found"))
    out.append("")
    out.append("# Days")
    for d in plan.days:
        out.append(f"Day {d.day}" + (f" ({d.date.isoformat()})" if d.date else "") + f": {d.title} — " + "; ".join(d.items)
                   + f" [~₹{d.est_cost_inr:,}]")
    if line := season_text.season_line(plan):
        out.append(f"{line} Never suggest any of that, or an outing to a place not listed here.")
    if plan.warnings:
        out.append("")
        out.append("# Warnings")
        out += [f"- {w}" for w in plan.warnings]
    if plan.ideas:
        out.append("")
        out.append("# Ways to make it fit: " + " ".join(i.text for i in plan.ideas))
    if plan.group_trips:
        out.append("")
        out.append("# Joinable group trips: " + "; ".join(
            f"{g.title} by {g.operator}" + (f" from ₹{g.price_from_inr:,}" if g.price_from_inr else "") for g in plan.group_trips[:3]))
    head = "\n".join(out)
    # Stops go last and share whatever room is left, so a 4-stop trip still fits.
    room = max_chars - len(head) - 50
    per = max(room // max(len(plan.stops), 1), 400)
    stops = "\n\n".join(stop_digest(s)[:per] for s in plan.stops)
    return (head + "\n\n# Stops\n" + stops)[:max_chars]


def section(plan: TripPlan, name: str) -> str:
    """Full detail for one part of the plan (used by the chat's plan_section tool)."""
    key = name.strip().lower()
    if key.startswith("day"):
        num = "".join(ch for ch in key if ch.isdigit())
        for d in plan.days:
            if str(d.day) == num:
                note = next((n.note for n in (plan.ai.day_notes if plan.ai else []) if n.day == d.day), None)
                return (f"Day {d.day} ({d.date}): {d.title}\n" + "\n".join(f"- {i}" for i in d.items)
                        + f"\nStay: {d.stay or '-'} · est ₹{d.est_cost_inr:,}" + (f"\nNote: {note}" if note else ""))
        return f"No day {num}; the trip has {len(plan.days)} days."
    if key in ("cost", "costs", "budget"):
        return "\n".join([f"Total {_inr(plan.total_cost)}", *(f"{k}: {_inr(v)}" for k, v in plan.cost_breakdown.items()),
                          *(f"Day {d.day}: ~₹{d.est_cost_inr:,}" for d in plan.days)])
    if key in ("transport", "routes", "legs"):
        return "\n".join(f"{_short(l.from_name)} → {_short(l.to_name)}:\n" + "\n".join(
            "  " + ("[IN THE PLAN] " if o is l.pick else "") + _route(o, plan.request.travelers) + "".join(
                f"\n    {x.mode.value} {x.from_place} → {x.to_place} {x.operator or ''} {x.depart or ''} {_inr(x.cost)}"
                + (f" book: {x.booking_url}" if x.booking_url else "") for x in o.legs)
            for o in l.options) for l in plan.legs) or "No routes."
    if key in ("group trips", "groups"):
        return "\n".join(f"{g.title} · {g.operator} · {g.duration or ''} · from ₹{g.price_from_inr or '?'} · {g.url}"
                         for g in plan.group_trips) or "None found."
    for st in plan.stops:
        if key in st.name.lower():
            return stop_digest(st, n_acts=30, n_insights=12) + (
                "\nWeb: " + "; ".join(f"{w.title} <{w.url}>" for w in st.web_finds[:6]) if st.web_finds else "")
    return f"Unknown section '{name}'. Try: day N, costs, transport, group trips, or a stop name ({', '.join(_short(s.name) for s in plan.stops)})."
