"""One total, one budget verdict. Code works these out; the model never gets to claim them."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

# Says whether the trip fits the budget. Advice that only uses the word stays: "a good budget hostel", "travel on a
# budget", "eat within ₹500 a day", "if the budget allows, there is a faster way".
_KIND = r"(?![\s*_-]+(?:hotel|hostel|stay|room|guest|homestay|lodg|accommodation|place|option|airline|flight|bus|cab|taxi|cafe|café|eater|restaurant|dhaba|meal|food|travel|trip|friendly|backpack|pick|choice|shop|categor|segment|range|tip))"
_MONEY = r"(?:₹|rs\.?|inr)\s*[\d,]+(?:\s*(?:k|lakh|lac))?"
_GAP = rf"(?:[\s*_\-:]|\b(?:your|the|our|my|his|her|their|this|that|a|an|of|total|overall|stated|set|given|planned|trip|whole|entire|original)\b|{_MONEY})*"
_ON_TRIP = r"\b(?:(?:the|this|your|whole|entire|overall)\s+(?:trip|plan|itinerary|cost)|total|everything)\b[^.!?।\n]"
_LIMIT = rf"\s+(?:(?:your|the)\s+)?[*_]*(?:limit\b|{_MONEY})"
_FITS = re.compile(  # the trip fits: false on a trip that is over budget
    rf"\b(?:with)?in(?:side)?{_GAP}\bbudget\b{_KIND}"
    rf"|\b(?:under|below|fits?|fitting|match\w*|meets?|less\s+than|cheaper\s+than)(?:\s+(?:in|into|within))?{_GAP}\bbudget\b{_KIND}"
    r"|\bunder-budget\b"
    rf"|{_ON_TRIP}{{0,40}}\b(?:within|under|below){_LIMIT}"
    rf"|\bwithin\s+(?:your|the)\s+(?:limit\b|{_MONEY})"
    r"|\b(?:trip|plan|total|cost|itinerary|it)(?:'s|’s| is| comes| stays| lands)[^.!?।\n]{0,20}\b(?:on|to|near)\s+budget\b"
    r"|\bbudget\s+(?:easily\s+|comfortably\s+)?(?:covers|is\s+enough|works|fits)\b"
    rf"|{_MONEY}[*_]*\s+(?:to\s+spare|spare|left\s+over)\b"
    r"|\b(?:can|able to|easily|comfortably)\s+(?:\w+\s+)?afford\s+(?:it|this|that|(?:the|this)\s+(?:trip|plan|whole|entire))\b"
    rf"|{_ON_TRIP}{{0,25}}\b(?:is|are|stays?|remains?|looks?)\b[^.!?।\n]{{0,15}}\b(?:affordable|budget-friendly)\b"
    r"|\bbudget-friendly\s+(?:trip|plan|itinerary)\b"
    r"|बजट\s*(?:में|के\s+(?:अंदर|भीतर|अन्दर)|से\s+कम)"
    r"|\bbudget\s+(?:mein|me|ke\s+(?:andar|bheetar)|se\s+kam)\b", re.I)
_OTHER = re.compile(  # over it, or anything else about how the two compare
    rf"\b(?:over|above|beyond|exceed\w*|against|than|outside|bust\w*|blow\w*|break\w*|with){_GAP}\bbudget\b{_KIND}"
    r"|\bover-budget\b"
    rf"|{_ON_TRIP}{{0,40}}\b(?:over|above|exceeds?){_LIMIT}"
    r"|(?<!if your )(?<!if the )(?<!if )\bbudget\b[*_]*\s+(?:is|isn['’]t|was|will|won['’]t|can|can['’]t|cannot|does|doesn['’]t|easily|comfortably|covers?|leaves?|works?|looks?|has|allows?)\b"
    r"|\b(?:left|room|spare|remaining|remains|leftover)\b[^.!?।\n]{0,15}\bbudget\b"
    r"|\bbudget\b[^.!?।\n]{0,15}\b(?:left|remaining|to spare)\b"
    rf"|{_MONEY}[*_]*\s+(?:left|remaining|(?:over|under|short)\b(?=\s*(?:[.,;!)*_]|$)))"
    r"|\b(?:cannot|can['’]?t|not)\s+(?:\w+\s+)?afford\s+(?:it|this|that|(?:the|this)\s+(?:trip|plan|whole|entire))\b"
    r"|बजट\s*से\s+(?:ज़्यादा|ज्यादा|अधिक|ऊपर|बाहर)"
    r"|\bbudget\s+se\s+(?:zyada|zyaada|jyada|upar|bahar)\b", re.I)
_SENTENCE = re.compile(r"(?<!\brs\.)(?<!\bno\.)(?<=[.!?।])[*_\"'”’)]*\s+", re.I)
_BULLET = re.compile(r"\s*(?:[-*•+]\s+|\d+[.)]\s+|#+\s+)?")


def rounded(low: int, high: int) -> int:
    """The typical cost, to the nearest ₹10 (the same rounding as the web's `typical`)."""
    return (low + high + 10) // 20 * 10


def budget_line(plan: Any) -> str | None:
    total, budget = plan.total_inr, plan.request.budget_inr
    if total is None or not budget:
        return None
    gap, limit = budget - total, f"your ₹{budget:,} budget"
    verdict = (f"is ₹{-gap:,} over {limit}" if gap < 0
               else f"is within {limit}, with ₹{gap:,} to spare" if gap else f"is exactly {limit}")
    return f"Budget check: the typical total of ₹{total:,} {verdict}."


def keep_sentences(text: str, ok: Callable[[str], bool]) -> str:
    """The text without the sentences that aren't `ok`; line breaks, lists and bold stay as they were."""
    lines = []
    for line in (text or "").split("\n"):
        head = _BULLET.match(line).group()
        body, parts, at = line[len(head):], [], 0
        for m in _SENTENCE.finditer(body):
            parts.append(body[at:m.end()])
            at = m.end()
        parts.append(body[at:])
        kept = [p for p in parts if not p.strip() or ok(p.strip())]
        if len(kept) == len(parts):
            lines.append(line)
        elif rest := "".join(kept).strip():
            lines.append(head + rest)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def without_claims(text: str) -> str:
    return keep_sentences(text, lambda s: not mentions_budget(s))


def says_it_fits(text: str) -> bool:
    return bool(_FITS.search(text or ""))


def with_verdict(text: str, line: str) -> str:
    """The text without its own budget claims, then the computed verdict: on its own line after a list or paragraphs."""
    text = without_claims(text)
    return f"{text}{chr(10) * 2 if chr(10) in text else ' '}{line}".strip()


def mentions_budget(text: str) -> bool:
    """Claims something about whether the trip fits the budget."""
    return says_it_fits(text) or bool(_OTHER.search(text or ""))
