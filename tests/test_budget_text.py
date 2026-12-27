"""Only claims about whether the trip fits the budget are taken out of the model's text; advice and layout stay."""

import pytest

from backend.app import llm, money
from backend.app.graph.agents import chat, critic, refine
from backend.app.graph.agents.brain import IntentBrief, brief_thought
from backend.app.graph.agents.narrator import state_budget
from backend.app.models import AiNotes, Mode, RefinePatch, TripRequestDraft
from tests.test_timeline import leg, option, out_journey, spiti


@pytest.mark.parametrize("text", [
    "Stay at Zostel, a good budget hostel.", "Stay in a budget hotel near the Mall.", "You can travel on a budget here.",
    "If the budget allows, there is a faster way: fly to Bhuntar.", "Eat within ₹500 a day.", "Leave an hour to spare.",
    "You can't afford to miss the sunrise.", "Budget ₹300 for the entry fee.", "There are budget options within walking distance.",
    "Dal and rice under ₹150 at the market.", "Cabs cost ₹2,500 over the pass.", "Lunch at a budget cafe under the bridge.",
    "Rooms in the budget range start at Rs. 800.", "बजट होटल में रुकें।"])
def test_advice_is_kept(text):
    assert money.without_claims(text) == text and not money.says_it_fits(text)


@pytest.mark.parametrize("text", [
    "This trip is within your budget.", "The total is over budget.", "It fits comfortably in your ₹40,000 budget.",
    "All of this is **within your ₹40,000 budget**.", "Your budget covers everything.", "You'll have ₹5,000 to spare.",
    "You can easily afford this trip.", "The plan stays within ₹40,000.", "The cost exceeds your budget by ₹3,000.",
    "Your budget is tight for this trip.", "6 days while keeping the budget under ₹20,000.", "Keeping your budget within 20000.",
    "I kept to your tight winter budget.", "These stays fit the extremely tight winter budget.", "You are ₹2,000 over.", "Budget fits comfortably at the typical ₹16,490.", "That leaves about ₹3,500 spare.", "यह यात्रा आपके बजट में है।", "Yeh trip aapke budget mein hai."])
def test_claims_are_dropped(text):
    assert money.without_claims(f"Carry cash. {text}") == "Carry cash."


def test_layout_survives():
    text = ("**Day 1**\n\n- Stay at Zostel, a good budget hostel. This fits your budget.\n- It is within budget.\n"
            "  1. Pay Rs. 500 at the gate. Carry cash.\n\nThe trip is **within your ₹40,000 budget.** Enjoy!")
    assert money.without_claims(text) == ("**Day 1**\n\n- Stay at Zostel, a good budget hostel.\n"
                                          "  1. Pay Rs. 500 at the gate. Carry cash.\n\nEnjoy!")
    assert money.with_verdict("- One\n- Two", "Budget check: x.") == "- One\n- Two\n\nBudget check: x."
    assert money.with_verdict("It is within budget.", "Budget check: x.") == "Budget check: x."
    assert money.with_verdict("One.", "") == "One."


def test_an_over_budget_trip_keeps_its_advice_and_layout():
    p = spiti(4, out_journey(), option(leg(Mode.bus, 600)))
    p.request.budget_inr = 1000
    p.days[2].items += ["Lunch at a budget cafe under the bridge", "This is within your budget"]
    p.ai = state_budget(AiNotes(overview="A calm trip.\n\n- Stay at a budget hostel. It fits your budget.\n- Carry cash.",
                                watch_outs=["Budget hostels fill up early."], savings=["You are over budget, so take the bus."]), p)
    critic.guard(p)
    assert p.ai.overview.startswith("A calm trip.\n\n- Stay at a budget hostel.\n- Carry cash.\n\nBudget check: ")
    assert p.ai.watch_outs == ["Budget hostels fill up early."] and p.ai.savings == ["You are over budget, so take the bus."]
    assert "Lunch at a budget cafe under the bridge" in p.days[2].items and "This is within your budget" not in p.days[2].items


@pytest.mark.parametrize("text", ["All of it stays under 20000.", "Everything for just ₹20,000!", "You only need Rs 20k.", "Sab kuch 20 hazaar mein ho jayega.",
                                  "सब कुछ ₹20,000 में हो जाएगा।", "Under 0.2 lakh in all."])
def test_naming_the_limit_is_a_claim_too(text):
    assert money.without_claims(f"Carry cash. {text}", 20000) == "Carry cash."
    assert money.without_claims(f"Carry cash. {text}", 35000) == f"Carry cash. {text}"  # another amount is just a price


SAID = "Extended your Spiti Valley trip to 6 days while keeping the budget under ₹20,000."  # live on mub6qd: it came to ₹25,240


@pytest.mark.parametrize("said,change,summary", [
    (SAID, {"days": 6}, "Extended your Spiti Valley trip to 6 days"),
    ("Make it 6 days and keep it under 20000", {"days": 6}, "Make it 6 days"),
    ("6 din ka trip aur budget 20k ke andar", {"days": 6}, "6 din ka trip"),
    ("यात्रा 6 दिन की और बजट ₹20,000 के अंदर।", {"days": 6}, "यात्रा 6 दिन की"),
    ("Keep it under ₹20,000, add Tabo", {"days": 6}, "Add Tabo"),
    ("6 days within ₹20,000", {"days": 6}, "6 days"),
    ("Make it 6 days within your budget of ₹15,000", {"days": 6, "budget_inr": 15000}, "6 days (budget limit: ₹15,000)"),
    ("Lower the budget to ₹15,000", {"budget_inr": 15000}, "Budget limit: ₹15,000"),
    ("Everything stays within budget", {}, "Your change"),
    ("Stay in budget hotels, by train", {}, "Stay in budget hotels, by train")])
def test_a_change_never_promises_the_budget(said, change, summary):
    assert refine.say_change(RefinePatch(summary=said, request_changes=TripRequestDraft(**change)), 20000) == summary


def talk(monkeypatch, text, calls=()):
    """The model says `text` a few letters at a time and makes the tool calls; its patch claims the budget is met."""
    async def stream(role, messages, **kw):
        for i in range(0, len(text), 7):
            yield {"type": "token", "text": text[i:i + 7]}
        yield {"type": "message", "message": {"role": "assistant", "content": text}, "tool_calls": list(calls)}

    async def patch(role, messages, model, **kw):
        return RefinePatch(summary=SAID, request_changes=TripRequestDraft(days=6))
    monkeypatch.setattr(llm, "stream", stream)
    monkeypatch.setattr(llm, "complete_json", patch)


def dear():
    p = spiti(4, out_journey(), option(leg(Mode.bus, 600)))
    p.request.budget_inr = p.total_inr - 5240
    return p


CALL = {"id": "1", "function": {"name": "propose_change", "arguments": '{"instruction": "6 days under 20000"}'}}


@pytest.mark.parametrize("calls", [[CALL], []])  # through the tool, or the model only says it did it
@pytest.mark.parametrize("user,end", [("Make it 6 days and keep it under 20000", "Planning the new version now."),
                                      ("isko 6 din ka kar do, 20000 ke andar", "Naya plan ab ban raha hai.")])
async def test_no_line_of_the_chat_says_the_change_fits_the_budget(monkeypatch, calls, user, end):
    p = dear()
    p.request.budget_inr = 20000
    talk(monkeypatch, "I've made it 6 days, all under ₹20,000. It fits your budget.", calls)
    events = [e async for e in chat.chat_turn(p, [], user)]
    assert events[-1]["content"] == f"Extended your Spiti Valley trip to 6 days. {end}"
    assert events[-1]["proposal"]["summary"] == "Extended your Spiti Valley trip to 6 days"
    assert not any("20,000" in str(e) or "budget" in str(e.get("text", "")) for e in events)  # not while it types either


async def test_an_answer_gives_the_computed_verdict_and_never_types_another(monkeypatch):
    p = dear()
    talk(monkeypatch, f"Carry cash in Kaza. All of it comes to under ₹{p.request.budget_inr:,}. It fits your budget.\nPack warm clothes.")
    events = [e async for e in chat.chat_turn(p, [], "Is this ok?")]
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Carry cash in Kaza. Pack warm clothes."
    assert events[-1]["content"] == f"Carry cash in Kaza.\nPack warm clothes.\n\n{money.budget_line(p)}" and "₹5,240 over" in events[-1]["content"]


def test_agents_do_not_judge_the_budget_before_the_total():
    said = "Cold but doable. I am picking the cheapest options to strictly respect your tight winter budget."
    assert brief_thought(IntentBrief(thought=said), ["Kaza"], 20000) == "Cold but doable."
    assert brief_thought(IntentBrief(thought="It all fits in 20k.", vibe="a cold trip"), ["Kaza"], 20000) == "Reading this as a cold trip, via Kaza."


def test_the_summary_of_an_over_budget_trip_never_names_the_limit_as_met():
    p = dear()
    p.ai = state_budget(AiNotes(overview=f"A cold trip. We are keeping the budget under ₹{p.request.budget_inr:,}. All for ₹{p.request.budget_inr:,}!"), p)
    critic.guard(p)
    assert p.ai.overview == f"A cold trip. {money.budget_line(p)}"
