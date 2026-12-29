"""One finished trip as a person reads it. The scoring page and the AI judge both get exactly this, so they score the same thing.

It never says which case it was, what the checks found or what anyone scored. Every line a reason can point at has an id:
d = a day, t = a journey, s = a stay, e = a web page the trip leaned on.
"""

from __future__ import annotations

from typing import Any

from .checks import typical

QUESTIONS = {
    "fit": ("Fits what was asked", "The right area, dates, people, budget and wishes, and nothing they ruled out."),
    "pace": ("Realistic pace", "Travel times and the time left at each place are bearable for these people, with some rest."),
    "places": ("Choice and order of places", "Good places for this trip and season, in an order that makes sense."),
    "advice": ("Advice is specific and useful", "Notes and tips are about these places and dates, true to the plan, and worth reading."),
}
SCALE = {1: "Would spoil the trip", 2: "Weak", 3: "Acceptable", 4: "Good", 5: "Excellent"}


def scorable(case: dict[str, Any], t: dict[str, Any]) -> bool:
    """A finished trip for a request that has a good answer."""
    return bool(t.get("plan")) and not case.get("refuse")


def _journey(i: int, leg: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"id": f"t{i}", "from": leg["from_name"], "to": leg["to_name"], "date": leg.get("date")}
    if not leg["options"]:
        return out | {"how": "No way found", "hours": None}
    o = leg["options"][leg["chosen"]]
    how = [f"{x['mode'].replace('_', ' ')}{f' ({x["operator"]})' if x.get('operator') else ''}"
           + (f" {x['from'].split(',')[0]} to {x['to'].split(',')[0]}" if len(o["legs"]) > 1 and x.get("from") and x.get("to") else "") for x in o["legs"]]
    out |= {"how": ", then ".join(how), "hours": round(sum(x.get("duration_min") or 0 for x in o["legs"]) / 60, 1),
            "notes": [x["notes"] for x in o["legs"] if x.get("notes")]}
    if o.get("group_cost"):
        out["fare_for_all_inr"] = typical({"total_cost": o["group_cost"]})
    if leg.get("depart_time") and leg.get("arrive_time") and leg.get("arrive_day") is not None:
        out["times"] = f"leaves day {leg['depart_day'] + 1} at {leg['depart_time']}, arrives day {leg['arrive_day'] + 1} at {leg['arrive_time']}"
    return out


def view(case: dict[str, Any], t: dict[str, Any]) -> dict[str, Any]:
    p, c = t["plan"], case["confirmed"]
    notes, review = p.get("day_notes") or {}, p.get("review") or {}
    split = "day_notes" in p  # older runs kept day notes, tips and watch-outs in one list
    return {
        "asked": {"words": case["text"], "from": c["origin"], "start": c["start"], "days": c["days"], "people": c["people"], "budget_inr": p["request"].get("budget_inr")},
        "cannot": review.get("summary") if review.get("status") == "blocked" else None,
        "overview": p.get("overview") or "",
        "journeys": [_journey(i, leg) for i, leg in enumerate(p["legs"], 1)],
        "days": [{"id": f"d{i}", "date": d.get("date"), "title": d["title"], "items": d["items"], "note": notes.get(str(i), "")} for i, d in enumerate(p["days"], 1)],
        "stays": [{"id": f"s{i}", "place": s["name"], "nights": s["nights"], "stay": s.get("stay") or ""} for i, s in enumerate(p["stops"], 1)],
        "total_inr": typical(p) if p.get("total_cost") else None,
        "tips": p.get("tips") if split else p.get("notes") or [],
        "watch_outs": [*(p.get("watch_outs") or []), *(p.get("warnings") or [])], "ideas": p.get("ideas") or [],
        "sources": [{k: e[k] for k in ("id", "stop", "url", "text")} for e in t.get("evidence", [])],
    }


def ids(v: dict[str, Any]) -> set[str]:
    return {x["id"] for k in ("journeys", "days", "stays", "sources") for x in v[k]}


def text(v: dict[str, Any]) -> str:
    """The same view as plain lines, for the judge."""
    a, out = v["asked"], []
    out += [f"ASKED: {a['words']}", f"SETTINGS: from {a['from']}, starting {a['start']}, {a['days']} days, {a['people']} people" + (f", budget ₹{a['budget_inr']:,} for all" if a["budget_inr"] else "")]
    if v["cannot"]:
        out.append(f"THE APP SAYS IT CAN'T BE DONE AS ASKED: {v['cannot']}")
    out += [f"OVERVIEW: {v['overview']}", "JOURNEYS:"]
    for j in v["journeys"]:
        fare = f", ₹{j['fare_for_all_inr']:,} for all" if j.get("fare_for_all_inr") else ""
        out.append(f"[{j['id']}] {j['from']} → {j['to']}, {j['date']}: {j['how']}, {j['hours']} h{fare}. {j.get('times', '')} {' '.join(j.get('notes', []))}".rstrip())
    out.append("DAYS:")
    for d in v["days"]:
        out.append(f"[{d['id']}] {d['date'] or ''} {d['title']}: {'; '.join(d['items'])}" + (f" NOTE: {d['note']}" if d["note"] else ""))
    out += ["STAYS:", *(f"[{s['id']}] {s['place']}, {s['nights']} nights: {s['stay'] or 'none picked'}" for s in v["stays"])]
    out.append(f"TOTAL: ₹{v['total_inr']:,} for all" if v["total_inr"] else "TOTAL: not given")
    for k, name in (("tips", "TIPS"), ("watch_outs", "WATCH OUT"), ("ideas", "OTHER IDEAS")):
        out += [f"{name}:", *(f"- {x}" for x in v[k])] if v[k] else []
    out += ["WEB PAGES:", *(f"[{e['id']}] {e['stop']}: {e['text']}" for e in v["sources"])] if v["sources"] else []
    return "\n".join(out)
