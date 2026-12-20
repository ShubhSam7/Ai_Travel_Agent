"""The part of India a trip was asked for, as a hard limit: which states its places may be in.

The AI may name any region; only real Indian states are kept. When it names none, the traveller's own words are
checked against data/wide_regions.yaml, so "north east" is never lost to a forgetful model.
"""

from __future__ import annotations

import re
import unicodedata

from pydantic import BaseModel, Field

from mcp_servers.common.geocode import STATES, Place, _state_ok, state_of
from mcp_servers.common.knowledge import load_yaml


class Region(BaseModel):
    name: str = ""
    states: list[str] = Field(default_factory=list)

    def holds(self, place: Place, typed: str = "") -> bool:
        """Is `place` inside? A place the map service gave no state for counts by the state written with it."""
        state = place.state or state_of(typed.partition(",")[2])
        return bool(state) and any(_state_ok(s, state) for s in self.states)


def _words(text: str) -> str:
    """Lower-case words only, in any script ("North-East!" → "north east")."""
    t = unicodedata.normalize("NFKC", text).lower()
    return " ".join(re.sub(r"[^\w\u0900-\u097F]+", " ", t).split())


def in_words(text: str | None) -> Region | None:
    """The wide region named in the traveller's own words. "North East India" is the North East, not North India."""
    t = f" {_words(text or '')} "
    for name, r in load_yaml("wide_regions.yaml").items():
        if any(f" {_words(a)} " in t for a in r["aliases"]):
            return Region(name=name, states=r["states"])
    return None


def states_in_words(text: str | None) -> list[str]:
    """States the traveller named as where to go. "from Kerala" and "Kerala se" are where they start."""
    t = f" {_words(text or '')} "
    return [s for s in sorted(STATES) if f" {_words(s)} " in t and f" from {_words(s)} " not in t and f" {_words(s)} se " not in t]


def settle(read: Region | None, text: str | None) -> Region | None:
    """The region to hold the trip to: what the AI read, cleaned up, else what the words say. None = anywhere."""
    said = in_words(text)
    if read and (read.name or read.states):
        states = [s for s in dict.fromkeys(state_of(x) for x in read.states) if s in STATES]
        known = in_words(read.name)
        # "Sikkim" is Sikkim, also when the model files it under "North East".
        named = [s for s in states_in_words(text) if s in states or (known and s in known.states)]
        if named:
            return Region(name=" / ".join(named), states=named)
        if known:
            return known  # our list of a region's states is complete; a model often forgets a few
        if states:
            return Region(name=read.name or " / ".join(states), states=states)
        if one := state_of(read.name):
            return Region(name=one, states=[one])
    return said
