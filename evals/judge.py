"""The AI judge: the same four questions a person answers, for one trip at a time. It only warns; the code checks decide.

The model must not have written the trip. The app uses gpt-oss and Gemini Flash Lite, so the judge is Qwen, which also has its own
free daily limit on Groq and takes nothing from the app's. Change the model or judge.md and it becomes a new version, to be tested again.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from . import scored, shown, trace
from .cases import ROOT

MODEL = "groq/qwen/qwen3.8-27b"
TOKENS_A_MINUTE = 8000  # Groq's free tier
ANSWER_TOKENS = 700


class Line(BaseModel):
    score: int = Field(ge=1, le=5, strict=True)
    reason: str = Field(min_length=3, max_length=600)
    points_at: list[str] = Field(min_length=1)


class Verdict(BaseModel):
    fit: Line
    pace: Line
    places: Line
    advice: Line


class LimitReached(RuntimeError):
    """The free daily limit is used up. What was judged is saved."""


def prompt() -> str:
    return (ROOT / "judge.md").read_text().format(questions="\n".join(f"- {k} ({name}): {what}" for k, (name, what) in shown.QUESTIONS.items()))


def version() -> str:
    return hashlib.sha256(f"{MODEL}\n{prompt()}".encode()).hexdigest()[:8]


def wrote_it(t: dict[str, Any]) -> bool:
    """The judge's model had a hand in this trip, so it would be marking its own work."""
    short = lambda m: m.split("/")[-1].lower()  # noqa: E731
    return short(MODEL) in {short(a["model"]) for a in t.get("ai", []) if a.get("model")}


def read(answer: str, known: set[str]) -> Verdict:
    """Four whole scores, each resting on something that is really in the plan."""
    m = re.search(r"\{.*\}", answer, re.S)
    v = Verdict.model_validate_json(m[0] if m else answer)
    for q in shown.QUESTIONS:
        line: Line = getattr(v, q)
        line.points_at = [i for i in (x.strip("[] ") for x in line.points_at) if i in known]
        if not line.points_at:
            raise ValueError(f"{q}: points at nothing in the plan")
    return v


async def ask(messages: list[dict[str, str]]) -> tuple[str, int]:
    """One call: the answer and the tokens it took. Waits once for a per-minute limit."""
    import litellm

    from backend.app.config import get_settings

    for wait in (65, None):
        try:
            r = await litellm.acompletion(model=MODEL, api_key=get_settings().groq_api_key, messages=messages, temperature=0, max_tokens=ANSWER_TOKENS,
                                          response_format={"type": "json_object"}, timeout=60, num_retries=0)
            return r.choices[0].message.content or "", r.usage.total_tokens
        except litellm.RateLimitError:
            if wait is None:
                raise LimitReached from None
            await asyncio.sleep(wait)
    raise LimitReached


async def judge(v: dict[str, Any]) -> tuple[dict[str, Any], int]:
    msgs = [{"role": "system", "content": prompt()}, {"role": "user", "content": f"<plan>\n{shown.text(v).replace('</plan>', '')}\n</plan>"}]
    used, last = 0, None
    for _ in range(2):
        answer, tokens = await ask(msgs)
        used += tokens
        try:
            return read(answer, shown.ids(v)).model_dump(), used
        except (ValidationError, ValueError) as e:
            last = e
            msgs = [*msgs[:2], {"role": "assistant", "content": answer}, {"role": "user", "content": f"That was not usable: {str(e)[:300]}\nAnswer again with only the JSON."}]
    raise ValueError(f"no usable answer: {str(last)[:200]}")


def saved(f: Path) -> dict[str, Any]:
    return json.loads(f.read_text()) if f.exists() else {}


async def fill(f: Path, rows: list[tuple[str, dict[str, Any], dict[str, Any]]]) -> dict[str, Any]:
    """Judge each (key, case, trip) that this version hasn't yet, saving after every one. Stopping is safe."""
    now, new = version(), 0
    for i, (key, case, t) in enumerate(rows):
        v = shown.view(case, t)
        same = hashlib.sha256(shown.text(v).encode()).hexdigest()[:12]
        have = saved(f).get(now, {}).get("trips", {}).get(key)
        if have and have["trip"] == same:
            continue
        if wrote_it(t):
            print(f"skip {key}: {MODEL} helped write this trip")
            continue
        try:
            scores, tokens = await judge(v)
        except LimitReached:
            print(f"The judge's free limit is used up, {len(rows) - i} trips to go. The same command carries on later (it resets within a day).")
            break
        except Exception as e:  # noqa: BLE001 — one bad answer must not lose the rest
            print(f"skip {key}: {type(e).__name__} {str(e)[:160]}")
            continue
        everything = saved(f)
        everything.setdefault(now, {"model": MODEL, "trips": {}})["trips"][key] = {"trip": same, "scores": scores, "at": dt.datetime.now().isoformat(timespec="seconds")}
        trace.save(f, everything)
        new += 1
        print(f"judged {key}", flush=True)
        if i + 1 < len(rows):
            await asyncio.sleep(min(60, tokens / TOKENS_A_MINUTE * 60 + 2))
    print(f"{new} newly judged by version {now}")
    return saved(f).get(now, {}).get("trips", {})


async def run(cases: list[dict[str, Any]], folder: Path) -> None:
    """Score every finished trip of a run, for the report's quality column."""
    await fill(folder / "judge.json", [(x["file"], x["case"], x["trip"]) for x in scored.finished(cases, folder)])


async def tune(name: str) -> None:
    """Score the tuning half and show where the judge and the person differ, with both reasons."""
    rows = [x for x in scored.trips(name) if x["half"] == "tune"]
    said = {no: r for no, r in scored.said(name, "owner").items() if no in scored.done(name, "owner")}
    got = await fill(scored.SCORED / name / "judge.json", [(str(x["no"]), x["case"], x["trip"]) for x in rows])
    for x in rows:
        no = str(x["no"])
        for q in shown.QUESTIONS if no in said and no in got else []:
            you, it = said[no]["scores"][q], got[no]["scores"][q]
            if abs(you - it["score"]) > scored.WITHIN:
                print(f"\ntrip {no}, {shown.QUESTIONS[q][0]}: you {you} ({said[no]['why'][q]})\n  judge {it['score']} ({it['reason']}) [{', '.join(it['points_at'])}]")


async def check(name: str, again: bool = False) -> None:
    """The one honest test, on the half nobody tuned on. Only totals are shown, so it can't be tuned on by accident."""
    f, rows = scored.SCORED / name / "judge.json", [x for x in scored.trips(name) if x["half"] == "check"]
    human, now = scored.done(name, "owner"), version()
    if missing := [x["no"] for x in rows if str(x["no"]) not in human]:
        raise SystemExit(f"The check waits for the owner's scores: {len(missing)} of {len(rows)} check trips are not scored yet.")
    if (used := [v for v, r in saved(f).items() if r.get("checked") and v != now]) and not again:
        raise SystemExit(f"These check trips already tested judge {', '.join(used)}. Pick and score a new set for an honest test, or add --again and the report will say so.")
    got = await fill(f, [(str(x["no"]), x["case"], x["trip"]) for x in rows])
    if all(str(x["no"]) in got for x in rows):
        everything = saved(f)
        everything[now].setdefault("checked", dt.datetime.now().isoformat())
        trace.save(f, everything)
