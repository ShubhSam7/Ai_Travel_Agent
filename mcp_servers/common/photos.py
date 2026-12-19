"""A real, freely licensed photo of a place, with its credit. Hand-picked files first (data/photos.yaml), then the
lead photo of its Wikivoyage or Wikipedia article, then Wikimedia Commons. Only files whose licence allows reuse, and
only when the article or file is really about that place: no photo is better than the wrong one."""

from __future__ import annotations

import html
import logging
import re
from typing import Any

from .geocode import norm
from .http import cache, fetch_json
from .knowledge import load_yaml

log = logging.getLogger("travel.photos")
COMMONS = "https://commons.wikimedia.org/w/api.php"
WIKIS = ("https://en.wikivoyage.org/w/api.php", "https://en.wikipedia.org/w/api.php")
FOUND_TTL, MISSING_TTL = 60 * 86_400, 3 * 86_400
NOT_A_VIEW = re.compile(r"\b(map|logo|flag|seal|emblem|locator|location|coat|chart|plan|diagram|poster|portrait|signboard|sign|board|ticket|"
                        r"stamp|coin|manuscript|inscription|minister|railway station|bus stand|school|college|hospital|office)\b", re.I)
FREE = re.compile(r"^(CC|Public domain|PD|No restrictions)", re.I)


def _title_matches(place: str, title: str) -> bool:
    """Every word of the place is in the title: "Great Himalayan National Park" ↔ "File:Great Himalayan National Park, Kullu.jpg"."""
    words = set(norm(re.sub(r"[_\-(),.]", " ", title)).split())
    return set(norm(place).split()) <= words


async def _details(files: list[str]) -> list[dict[str, Any]]:
    if not files:
        return []
    data = await fetch_json(COMMONS, params={
        "action": "query", "format": "json", "titles": "|".join(f if f.startswith("File:") else f"File:{f}" for f in files[:12]),
        "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 1280}, ttl=7 * 86_400, retries=1, timeout=8)
    q = data.get("query") or {}
    back = {n["to"]: n["from"] for n in q.get("normalized") or []}
    by = {}
    for p in (q.get("pages") or {}).values():
        if i := (p.get("imageinfo") or [None])[0]:
            by[p["title"]] = by[back.get(p["title"], p["title"])] = {**i, "title": p["title"]}
    return [by[k] for f in files if (k := f if f.startswith("File:") else f"File:{f}") in by]


def _usable(i: dict[str, Any], strict: bool = True) -> dict[str, Any] | None:
    meta = i.get("extmetadata") or {}
    text = lambda k: html.unescape(re.sub(r"<[^>]+>", "", (meta.get(k) or {}).get("value", ""))).strip()  # noqa: E731
    w, h, name = i.get("width") or 0, i.get("height") or 1, i["title"].removeprefix("File:").rsplit(".", 1)[0].replace("_", " ")
    if i.get("mime") != "image/jpeg" or not FREE.match(text("LicenseShortName")):
        return None
    if strict and (w < 1000 or not 1.15 <= w / h <= 2.8 or NOT_A_VIEW.search(name)):
        return None
    return {"src": (i.get("thumburl") or i["url"]).split("?")[0], "title": name[:120], "by": re.sub(r"\s+", " ", text("Artist"))[:60] or "Unknown",
            "license": text("LicenseShortName"), "page": i["descriptionurl"]}


async def _article_photos(api: str, place: str, state: str | None) -> list[str]:
    data = await fetch_json(api, params={
        "action": "query", "format": "json", "generator": "search", "gsrsearch": f"{place} {state or ''}".strip(), "gsrlimit": 4,
        "prop": "pageimages", "piprop": "name", "pilimit": 4}, ttl=7 * 86_400, retries=1, timeout=8)
    pages = sorted(((data.get("query") or {}).get("pages") or {}).values(), key=lambda p: p.get("index", 9))
    return [p["pageimage"] for p in pages if p.get("pageimage") and _title_matches(place, p["title"])]


async def _commons_photos(place: str, state: str | None) -> list[str]:
    data = await fetch_json(COMMONS, params={
        "action": "query", "format": "json", "list": "search", "srsearch": f'"{place}" {state or "India"} filetype:bitmap',
        "srnamespace": 6, "srlimit": 12}, ttl=7 * 86_400, retries=1, timeout=8)
    return [s["title"] for s in (data.get("query") or {}).get("search") or [] if _title_matches(place, s["title"])]


async def photo(label: str) -> dict[str, Any] | None:
    """`label`: "Jibhi, Himachal Pradesh" or "Konkan (Ratnagiri), Maharashtra"."""
    name, _, state = (x.strip() for x in label.partition(","))
    if m := re.match(r"^(.+?) \((.+)\)$", name):  # a region with its base town: the town's photo, then the region's
        tries = [m.group(2), m.group(1)]
    else:
        tries = [name]
    key = f"photo2:{norm(label)}"
    if (hit := cache().get(key)) is not None:
        return hit or None
    found, failed = None, False
    for place in tries:
        picked = next((v for k, v in load_yaml("photos.yaml").items() if norm(k) == norm(place)), None)
        sources = [lambda p=place, a=api: _article_photos(a, p, state) for api in WIKIS] + [lambda p=place: _commons_photos(p, state)]
        try:
            if picked:
                found = next((u for i in await _details([picked]) if (u := _usable(i, strict=False))), None)
        except Exception as e:  # noqa: BLE001
            failed = True
            log.info("photo %r: %s", label, e)
        for source in sources if not found else []:
            try:
                found = next((u for i in await _details(await source()) if (u := _usable(i))), None)
            except Exception as e:  # noqa: BLE001 — photos are decoration: never an error for the page
                failed = True
                log.info("photo %r: %s", label, e)
            if found:
                break
        if found:
            break
    if found or not failed:
        cache().set(key, found or {}, FOUND_TTL if found else MISSING_TTL)
    return found
