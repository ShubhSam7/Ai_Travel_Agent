"""Refine agent: "make it cheaper", "add Hampi", "swap day 3 for scuba" → a RefinePatch → a new TripRequest.

The re-plan itself reuses the parent's tool results by cache key (see research.py), so only steps whose inputs
changed run again: a budget change re-runs almost nothing, a new stop runs that stop and the legs touching it.
"""

from __future__ import annotations

import json
import re

from backend.app import llm, money, prompts
from backend.app.digest import plan_digest
from backend.app.models import RefinePatch, TripPlan, TripRequest


async def make_patch(plan: TripPlan, instruction: str, said: str | None = None) -> RefinePatch:
    """`said` is the user's own message (the chat model may have rephrased it in English), for the summary's language."""
    req = plan.request
    system = prompts.REFINE.format(
        request=json.dumps(req.model_dump(mode="json", exclude={"description"}), ensure_ascii=False),
        digest=plan_digest(plan, max_chars=4000), instruction=instruction.replace('"', "'")[:500],
        said=(said or instruction).replace('"', "'")[:500], language_rule=prompts.reply_language(said or instruction))
    patch = await llm.complete_json("reasoner", [{"role": "system", "content": system},
                                                 {"role": "user", "content": instruction[:500]}],
                                    RefinePatch, temperature=0.1, max_tokens=900)
    patch = only_what_was_asked(patch, plan, f"{instruction} {said or ''}")
    patch.summary = say_change(patch, req.budget_inr)
    return patch


MONEY = re.compile(r"₹|\brs\.?\b|budget|cheap|cost|price|afford|expensive|spend|money|paisa|paise|sasta|sasti|mehng|kharch|\d+\s*k\b|\d{4,}", re.I)
PACE = re.compile(r"pace|relax|slow|rush|packed|tired|tiring|rest|aaram|thak|busy|chill|fast-paced|leisure", re.I)


def only_what_was_asked(patch: RefinePatch, plan: TripPlan, words: str) -> RefinePatch:
    """Models like to be helpful: a "train to Delhi" also came back with a new budget and pace. Drop changes nobody asked
    for, and day text written for a travel day (the journey is planned from route_prefs, so the text would contradict it)."""
    c = patch.request_changes
    if c.budget_inr is not None and not MONEY.search(words):
        c.budget_inr = None
    if not MONEY.search(words):
        patch.clear = [f for f in patch.clear if f != "budget_inr"]
    if c.pace is not None and not PACE.search(words):
        c.pace = None
    if patch.route_prefs:
        travel = {i + 1 for i, d in enumerate(plan.days) if d.title.startswith(("Travel", "Return", "Head home"))} | {1, len(plan.days)}
        patch.day_overrides = [d for d in patch.day_overrides if d.day not in travel]
    return patch


def say_change(patch: RefinePatch, budget: int | None) -> str:
    """The summary is written before the new trip is priced ("6 days while keeping the budget under ₹20,000"), so what
    it says about money goes. A new limit is named as a limit."""
    c = patch.request_changes
    limit = c.budget_inr or budget
    if not money.mentions_budget(patch.summary, limit):
        return patch.summary
    said = money.only_the_change(patch.summary, limit) or (f"{c.days} days" if c.days else "")
    new = f"budget limit: ₹{c.budget_inr:,}" if c.budget_inr else ""
    return f"{said} ({new})" if said and new else said or new.capitalize() or "Your change"


def learn(req: TripRequest, hints: list[dict]) -> TripRequest:
    """Lasting preferences stated in the same message apply to this new version too, not just to future trips."""
    if not hints:
        return req
    dna = dict(req.traveler_dna or {})
    for h in hints:
        key = {"dislike": "dislikes", "transit": "transitPreferences"}.get(h["kind"])
        if key:
            dna[key] = list(dict.fromkeys([h["value"], *(dna.get(key) or [])]))[:8]
    return req.model_copy(update={"traveler_dna": dna})


def _same_place(a: str, b: str) -> bool:
    names = lambda s: {x.strip(" )").lower() for x in s.split(",")[0].split(" (")}  # "Konkan (Ratnagiri)" is both
    return bool(names(a) & names(b))


def apply_patch(req: TripRequest, patch: RefinePatch) -> TripRequest:
    base = req.model_dump(mode="json")
    # Work on the explicit stop list, whichever way the original request named its destination.
    base["stops"] = [s.model_dump(mode="json") for s in req.stop_list()]
    base["destination"] = None
    changes = patch.request_changes
    if changes.start_date or changes.days:
        base["return_date"] = None  # it would contradict the new dates
    merged = changes.merged_into(base)
    if "budget_inr" in patch.clear or changes.budget_inr == 0:  # ₹0 is no budget, not a budget of nothing
        merged["budget_inr"] = None
    if patch.remove_stops:
        merged["stops"] = [s for s in merged["stops"] if not any(_same_place(s["place"], r) for r in patch.remove_stops)]
    if patch.route_prefs:  # the newest wish for a leg wins; "all" replaces everything said before
        legs = {p.leg for p in patch.route_prefs}
        kept = [] if "all" in legs else [p for p in base.get("route_prefs") or [] if p["leg"] not in legs]
        merged["route_prefs"] = kept + [p.model_dump(mode="json") for p in patch.route_prefs]
    if changes.days and all(s["nights"] for s in merged["stops"]) and sum(s["nights"] for s in merged["stops"]) + 1 < changes.days:
        # "Make it 6 days": the new days have to go somewhere, so nights kept from before no longer hold.
        old = {s["place"]: s["nights"] for s in base["stops"]}
        for s in merged["stops"]:
            if len(merged["stops"]) == 1 or old.get(s["place"]) == s["nights"]:
                s["nights"] = None
    added = len(merged["stops"]) - len(base["stops"])
    if added > 0 and not changes.days and not changes.return_date:
        # "Add Hampi" means a longer trip, not squeezing the old stops: ~2 nights per new stop.
        nights = [s.nights for s in req.stop_list()]
        old_days = req.days or (sum(nights) + 1 if nights and all(n is not None for n in nights) else None)
        if old_days:
            merged["days"] = old_days + 2 * added
    return TripRequest.model_validate(merged)

