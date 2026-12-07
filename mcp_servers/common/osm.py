"""OpenStreetMap Overpass helper with public-mirror fallback."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .http import fetch_json

# The main instance (overpass-api.de) is often saturated and queues requests for 30s+,
# so community mirrors go first and each gets a short per-request timeout.
OVERPASS_MIRRORS = [
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
PER_MIRROR_TIMEOUT = 15.0


@dataclass
class OsmFeature:
    osm_id: str
    name: str
    lat: float
    lon: float
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def url(self) -> str:
        kind, _, num = self.osm_id.partition("/")
        return f"https://www.openstreetmap.org/{kind}/{num}"


async def overpass(selectors: list[str], lat: float, lon: float, radius_m: int, limit: int = 200,
                   timeout: float | None = None, retries: int = 2) -> list[OsmFeature]:
    """Run `nwr(around)[selector];` for each selector and return named features (ways/relations use their center)."""
    around = f"(around:{radius_m},{lat:.5f},{lon:.5f})"
    body = "".join(f"nwr{around}{sel}[name];" for sel in selectors)
    query = f"[out:json][timeout:15];({body});out center tags {limit};"
    data = await fetch_json(OVERPASS_MIRRORS, method="POST", data={"data": query}, ttl=7 * 86_400,
                            timeout=timeout or PER_MIRROR_TIMEOUT, retries=retries)
    out: list[OsmFeature] = []
    for el in data.get("elements", []):
        tags: dict[str, Any] = el.get("tags", {})
        lat_ = el.get("lat") or el.get("center", {}).get("lat")
        lon_ = el.get("lon") or el.get("center", {}).get("lon")
        if lat_ is None or not tags.get("name"):
            continue
        out.append(OsmFeature(f"{el['type']}/{el['id']}", tags.get("name:en") or tags["name"], lat_, lon_, tags))
    return out
