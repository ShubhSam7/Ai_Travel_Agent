"""Load the eval cases and refuse a mistyped one: a typo here would look like the AI's mistake."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent
KEYS = {"id", "kind", "text", "confirmed", "read", "states", "places", "must", "avoid", "asks", "refuse", "held_back", "shut", "then", "look_up"}
READ = {"region", "days", "people", "start", "origin", "budget", "month", "places", "must", "avoid", "none"}
THEN = {"say", "days", "budget"}


def load(ids: list[str] | None = None, held_back: bool = False) -> list[dict[str, Any]]:
    """Every case, or the ones named. Held-back cases only come when asked for, so prompts aren't tuned on them."""
    out: list[dict[str, Any]] = []
    for f in sorted((ROOT / "cases").glob("*.yaml")):
        out += yaml.safe_load(f.read_text())
    seen: set[str] = set()
    for c in out:
        bad = (set(c) - KEYS) | (set(c.get("read", {})) - READ) | (set(c.get("then", {})) - THEN)
        if bad or c["id"] in seen or set(c["confirmed"]) != {"origin", "start", "days", "people"}:
            raise ValueError(f"case {c.get('id')}: unknown field, repeated id or incomplete `confirmed` {sorted(bad)}")
        seen.add(c["id"])
    if ids:
        if missing := set(ids) - seen:
            raise ValueError(f"no such case: {', '.join(sorted(missing))}")
        return [c for c in out if c["id"] in ids]
    return [c for c in out if held_back or not c.get("held_back")]
