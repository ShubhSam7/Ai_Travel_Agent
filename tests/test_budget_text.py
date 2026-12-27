"""Only claims about whether the trip fits the budget are taken out of the model's text; advice and layout stay."""

import pytest

from backend.app import money
from backend.app.graph.agents import critic
from backend.app.graph.agents.narrator import state_budget
from backend.app.models import AiNotes, Mode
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
    "Your budget is tight for this trip.", "You are ₹2,000 over.", "Budget fits comfortably at the typical ₹16,490.", "That leaves about ₹3,500 spare.", "यह यात्रा आपके बजट में है।", "Yeh trip aapke budget mein hai."])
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
