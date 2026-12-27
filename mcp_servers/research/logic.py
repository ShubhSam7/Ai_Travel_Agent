"""Local knowledge from people who've been there: Reddit (keyless, see reddit.py), Instagram and X
(ScrapeCreators, no account login), plus free web search (DuckDuckGo) for group trips and activities.

Credits: ScrapeCreators charges ~1 credit per call. Every call is cached for 30 days and skipped
when the balance drops below SOCIAL_MIN_CREDITS, so a trip costs at most ~3 credits per stop.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import html
import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from backend.app.config import get_settings
from backend.app.models import GroupTrip, Insight, InsightType, WebFind
from mcp_servers.common.http import USER_AGENT, PermanentError, cache, fetch_json

from . import reddit

log = logging.getLogger("research")
SC_BASE = "https://api.scrapecreators.com"
MONTH = 30 * 86_400
WEEK = 7 * 86_400
_credits: dict[str, int | None] = {"remaining": None}

TRAVEL_WORDS = re.compile(
    r"\b(trip|travel|visit|beach|trek|hike|stay|hostel|homestay|cafe|caf[eé]|itinerary|budget|₹|rs\.?|"
    r"scuba|snorkel|rafting|sunset|sunrise|temple|fort|waterfall|camp|backpack|solo|weekend|bus|train|"
    r"monsoon|season|crowd|avoid|tips?|must|hidden|offbeat|food|eat|resort|island|lake|view(point)?)\b",
    re.I,
)


# ------------------------------------------------------------------ helpers

def _cached(key: str) -> Any | None:
    return cache().get("research:" + key)


def _store(key: str, value: Any, ttl: float) -> None:
    cache().set("research:" + key, value, ttl)


def classify(text: str) -> InsightType:
    t = text.lower()
    if re.search(r"\b(scam|cheat|overcharg|fake|fraud|touts?)\b", t):
        return InsightType.scam
    if re.search(r"\b(avoid|careful|beware|unsafe|danger|don'?t|warning|leech|landslide|closed)\b", t):
        return InsightType.warning
    if re.search(r"\b(hidden|offbeat|less crowded|secret|underrated|gem)\b", t):
        return InsightType.hidden_gem
    if re.search(r"(₹|\brs\.?\s?\d|\bbudget\b|\bcost\b|\bcheap\b|\bprice\b)", t):
        return InsightType.budget
    if re.search(r"\b(food|eat|cafe|caf[eé]|restaurant|thali|seafood|breakfast|dinner)\b", t):
        return InsightType.food
    return InsightType.tip


def clean(text: str, limit: int = 300) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"(#\w+\s*){3,}", "", text)          # trailing hashtag walls
    text = re.sub(r"[‍️]", "", text)
    text = re.sub(r"\s+", " ", text).strip(" .-|")
    if len(text) > limit:
        cut = text[:limit]
        text = cut[: cut.rfind(" ")] + "…" if " " in cut else cut + "…"
    return text


# A search result's title is sometimes several titles run together: "Best trails in Kaza | AllTrailsTHE 5 BEST Kaza…".
_RUN_ON = re.compile(r"^(.{10,}?\s[|\-–—]\s[A-Z][a-z]+(?:[A-Z][a-z]+)*)(?=\d|[A-Z]{2,}).{25,}$", re.S)


def one_title(title: str) -> str:
    """Only the first title of a run-together one."""
    return _RUN_ON.sub(r"\1", (title or "").strip())


NOT_TRAVEL = re.compile(r"\b(film|movie|trailer|song|album|cricket|ipl|election|mla|bjp|congress|box office|ott|netflix)\b", re.I)


BOILERPLATE = re.compile(r"^(a place for|welcome to r/|this subreddit|a community for|subreddit for)|\bsubreddit\b", re.I)


def looks_like_tip(text: str) -> bool:
    letters = [c for c in text if c.isalpha()][:80]  # judge the opening: shouty posts lead in caps
    shouting = letters and sum(c.isupper() for c in letters) / len(letters) > 0.6
    return len(text) >= 40 and not shouting and not BOILERPLATE.search(text.strip())


def in_region(place: str) -> str:
    """"Kaza, Himachal Pradesh" → "Kaza Himachal Pradesh": searches always say which region."""
    return " ".join(x.strip() for x in place.split(",")[:2] if x.strip())


def mentions(text: str, place: str) -> bool:
    """Whether the text names the place itself (not merely its state). "Konkan (Ratnagiri)" matches either name."""
    names = [n.strip() for n in re.split(r"[()/]", place.split(",")[0]) if n.strip()]
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text or "", re.I) for n in names)


def relevant(text: str, place: str, min_hits: int = 1) -> bool:
    hits = len(set(m.group(0).lower() for m in TRAVEL_WORDS.finditer(text)))
    return (hits >= min_hits and looks_like_tip(text) and not NOT_TRAVEL.search(text)
            and (mentions(text, place) or "#" + re.sub(r"[^a-z0-9]", "", place.split(",")[0].lower()) in text.lower()))


def dedupe(items: list[Insight]) -> list[Insight]:
    seen, out = set(), []
    for i in items:
        sig = re.sub(r"\W+", "", i.text.lower())[:60]
        if sig not in seen:
            seen.add(sig)
            out.append(i)
    return out


def _num(v: Any) -> int | None:
    try:
        return int(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ ScrapeCreators

async def _sc(path: str, params: dict[str, Any]) -> dict | None:
    s = get_settings()
    if not s.scrapecreators_api_key:
        return None
    key = f"sc:{path}:{json.dumps(params, sort_keys=True)}"
    if (hit := _cached(key)) is not None:
        return hit
    if _credits["remaining"] is not None and _credits["remaining"] < s.social_min_credits:
        log.warning("ScrapeCreators credits low (%s) — skipping %s", _credits["remaining"], path)
        return None
    try:
        data = await fetch_json(SC_BASE + path, params=params, headers={"x-api-key": s.scrapecreators_api_key},
                                ttl=0, retries=2, timeout=60)
    except (PermanentError, RuntimeError) as e:
        log.warning("ScrapeCreators %s failed: %s", path, e)
        if isinstance(e, PermanentError) and e.status == 402:
            _credits["remaining"] = 0
        return None
    if isinstance(data, dict) and data.get("credits_remaining") is not None:
        _credits["remaining"] = _num(data["credits_remaining"])
    _store(key, data, MONTH)
    return data


async def credits() -> int | None:
    s = get_settings()
    if not s.scrapecreators_api_key:
        return None
    try:
        d = await fetch_json(SC_BASE + "/v1/account/credit-balance", headers={"x-api-key": s.scrapecreators_api_key}, ttl=0, retries=1)
        _credits["remaining"] = _num(d.get("creditCount"))
    except (PermanentError, RuntimeError):
        pass
    return _credits["remaining"]


async def instagram_insights(place: str, limit: int = 6) -> list[Insight]:
    tag = re.sub(r"[^a-z0-9]", "", place.split(",")[0].lower())
    data = await _sc("/v1/instagram/search/hashtag", {"hashtag": tag, "date_posted": "last-year"})
    out = []
    for p in (data or {}).get("posts", []):
        cap = p.get("caption") or ""
        if p.get("is_ad") or not relevant(cap, place):
            continue
        text = clean(cap)
        if len(text) < 40:
            continue
        out.append(Insight(type=classify(cap), place=place, text=text, source="instagram", source_url=p.get("url"),
                           author=(p.get("owner") or {}).get("username"), engagement=_num(p.get("like_count")),
                           posted=(p.get("taken_at") or "")[:10] or None))
    return sorted(out, key=lambda i: -(i.engagement or 0))[:limit]


async def x_insights(place: str, limit: int = 5) -> list[Insight]:
    name = place.split(",")[0].strip()
    data = await _sc("/v1/twitter/search/posts", {"query": f"{in_region(place)} trip"})  # long phrases match nothing
    out = []
    for t in (data or {}).get("posts", []):
        leg = t.get("legacy") or {}
        text = leg.get("full_text") or ""
        if not relevant(text, place, min_hits=2):  # X is noisy: demand two travel signals
            continue
        posted = None
        try:
            posted = dt.datetime.strptime(leg.get("created_at", ""), "%a %b %d %H:%M:%S %z %Y").date().isoformat()
        except ValueError:
            pass
        out.append(Insight(type=classify(text), place=place, text=clean(text), source="x", source_url=t.get("url"),
                           author=(t.get("url") or "").split("/")[3] if (t.get("url") or "").count("/") > 3 else None,
                           engagement=_num(leg.get("favorite_count")), posted=posted))
    return sorted(out, key=lambda i: -(i.engagement or 0))[:limit]


# ------------------------------------------------------------------ Reddit (keyless: search + public .json)

_SNIPPET_DATE = re.compile(r"^\s*(?:\d{1,2} \w{3,9} \d{4}|\w{3,9} \d{1,2}, \d{4}|\d+ (?:days?|weeks?|months?|years?) ago)\s*[—–-]\s*")


# The opening post of a "help me plan" thread: a question, not a tip.
_ASKING = re.compile(r"^(?:hi|hey|hello)\b|\b(?:i'?m|we'?re|i am) planning\b|\bneed (?:help|suggestions?|advice)\b|\?", re.I)


def _snippet_rows(found: list[dict]) -> list[dict]:
    """Tips from the search engine's excerpt of each thread, for when Reddit itself can't be read
    (it blocks most cloud servers, and the paid ScrapeCreators fallback may be out of credits)."""
    rows = []
    for f in found:
        text = _SNIPPET_DATE.sub("", f.get("snippet") or "").strip().rstrip(".… ").strip()
        if len(text) > 60 and not _ASKING.search(text[:90]):
            rows.append({"text": text, "score": None, "url": f["url"], "author": None, "posted": None, "thread": f["title"]})
    return rows


def _reddit_rows(place: str) -> list[dict]:
    found = [f for f in reddit.search_reddit_urls(f"{in_region(place)} trip tips", 5)
             if mentions(f"{f.get('title', '')} {f.get('snippet', '')}", place)]
    rows = []
    for t in reddit.fetch_threads([f["url"] for f in found[:3]], max_comments=8):
        for c in t["comments"]:
            if len(c["body"]) > 60 and (c.get("score") or 0) >= 1:
                posted = dt.datetime.fromtimestamp(c["created_utc"], dt.UTC).date().isoformat() if c.get("created_utc") else None
                link = f"https://www.reddit.com{c['permalink']}" if c.get("permalink") else t["url"]
                rows.append({"text": c["body"], "score": c.get("score"), "url": link, "author": c.get("author"),
                             "posted": posted, "thread": t["title"]})
    # Plus the search engine's excerpt of each thread: the only text when Reddit blocks the server, and a
    # second chance when the readable comments are chatter. Upvoted comments still rank first.
    return rows + _snippet_rows(found)


async def reddit_insights(place: str, limit: int = 6) -> list[Insight]:
    key = f"reddit7:{place.lower()}"  # v7: only threads that name the place
    rows = _cached(key)
    if rows is None:
        try:
            rows = await asyncio.to_thread(_reddit_rows, place)
            _store(key, rows, MONTH if rows else 86_400)
        except Exception as e:  # search engine or network down: carry on without Reddit, retry soon
            log.warning("reddit research failed for %s: %s", place, e)
            rows = []
            _store(key, rows, 600)
    out = [Insight(type=classify(r["text"]), place=place, text=clean(r["text"]), source="reddit", source_url=r["url"],
                   author=r.get("author"), engagement=r.get("score"), posted=r.get("posted"))
           for r in rows if TRAVEL_WORDS.search(r["text"]) and looks_like_tip(r["text"])]
    return dedupe(sorted(out, key=lambda i: -(i.engagement if i.engagement is not None else 0.5)))[:limit]


# ------------------------------------------------------------------ free web search

def _ddg(query: str, n: int) -> list[dict]:
    from ddgs import DDGS

    try:
        return DDGS().text(query, max_results=n, region="in-en")
    except Exception:
        try:
            return DDGS().text(query, max_results=n)
        except Exception as e:
            log.info("ddg no results for %r: %s", query, e)
            return []


def _is_web_url(url: str | None) -> bool:
    """Search engines sometimes return their own relative redirect paths ("/go/v1/…"): not a site we can link to."""
    return bool(url) and urlparse(url).scheme in ("http", "https") and bool(urlparse(url).hostname)


async def web_search(query: str, n: int = 8) -> list[dict]:
    key = f"ddg:{query.lower()}:{n}"
    if (hit := _cached(key)) is None:
        hit = await asyncio.to_thread(_ddg, query, n)
        _store(key, hit, WEEK if hit else 3600)
    return [{**r, "title": one_title(r.get("title", ""))} for r in hit if _is_web_url(r.get("href"))]  # also cleans results cached before this check


PRICE_RE = re.compile(r"(?:₹|rs\.?|inr)\s?([1-9]\d{0,2}(?:,\d{2,3})+|[1-9]\d{2,5})(?!\d)", re.I)
PRICED_RE = re.compile(r"(?:starting|starts|from|price|onwards|per person|/person|\bpp\b|per head|cost)[^₹]{0,30}"
                       r"(?:₹|rs\.?|inr)\s?([1-9]\d{0,2}(?:,\d{2,3})+|[1-9]\d{2,5})(?!\d)", re.I)
DUR_RE = re.compile(r"\b(\d{1,2})\s*N\s*[/&\-, ]?\s*(\d{1,2})\s*D\b|\b(\d{1,2})\s*(?:days?|D)\s*[/&\-, ]?\s*(\d{1,2})\s*(?:nights?|N)\b", re.I)
SCHED_RE = re.compile(r"\b(every\s+(?:friday|saturday|weekend|thursday|week))\b|\b(\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*)\b", re.I)
FROM_RE = re.compile(r"\bfrom\s+(mumbai|pune|bangalore|bengaluru|delhi|hyderabad|chennai|kolkata|ahmedabad|chandigarh|goa)\b", re.I)


def prices(text: str, lo: int = 1500, hi: int = 150_000, labelled_only: bool = False) -> list[int]:
    """INR amounts in `text` within [lo, hi]. labelled_only: only amounts next to "price/from/per person"."""
    vals = []
    for m in (PRICED_RE if labelled_only else PRICE_RE).finditer(text):
        v = int(m.group(1).replace(",", ""))
        if lo <= v <= hi:
            vals.append(v)
    return vals


def duration_of(text: str) -> str | None:
    m = DUR_RE.search(text)
    if not m:
        return None
    if m.group(1):
        return f"{m.group(1)}N/{m.group(2)}D"
    return f"{m.group(4)}N/{m.group(3)}D"


async def _page_text(url: str) -> str:
    """Fetch an operator page and reduce it to plain text (regex-parsed only; nothing is executed)."""
    key = f"page:{url}"
    if (hit := _cached(key)) is not None:
        return hit
    try:
        async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=8, follow_redirects=True) as c:
            r = await c.get(url)
            raw = r.text[:600_000] if r.status_code == 200 and "html" in r.headers.get("content-type", "") else ""
    except httpx.HTTPError:
        raw = ""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = re.sub(r"\s+", " ", text)[:40_000]
    _store(key, text, WEEK)
    return text


# Aggregators and package sellers aren't "join a group of strangers" trips; social/encyclopedic sites aren't operators.
SKIP_DOMAINS = ("reddit.com", "youtube.com", "wikipedia.org", "wikivoyage.org", "scribd.com", "quora.com",
                "tripadvisor", "facebook.com", "instagram.com", "x.com", "twitter.com", "pinterest.", "makemytrip.",
                "yatra.com", "wanderlog.", "holidify.", "goibibo.", "cleartrip.", "booking.com", "agoda.", "airbnb.",
                "trawell.in", "traveltriangle.", "tourmyindia.", "justdial.", "medium.com", "linkedin.")
TRIP_WORDS = re.compile(r"\b(group|backpacking|trip|tour|package|departure|community|batch|weekend getaway|trek)\b", re.I)
BLOG_WORDS = re.compile(r"\b(real costs?|guide|itinerary|how to|things to do|places to visit|best places|tips|"
                        r"my (?:trip|experience)|blog|review|travelogue)\b", re.I)
GROUP_WORDS = re.compile(r"\b(group|backpack(?:ing|ers)?|community|batch(?:es)?|fixed departures?|departure dates|"
                         r"solo travell?ers|strangers|join (?:us|our))\b", re.I)


def _operator(url: str) -> str:
    host = urlparse(url).hostname or url
    host = re.sub(r"^www\.", "", host)
    return host.split(".")[0].replace("-", " ").title()


async def group_trips(dest: str, origin: str, month: int | None, budget_pp: int | None, limit: int = 8) -> list[GroupTrip]:
    """Scheduled group / community trips (join with strangers) to `dest`, best matches first."""
    name, frm = dest.split(",")[0].strip(), origin.split(",")[0].strip()
    mname = dt.date(2000, month, 1).strftime("%B") if month else ""
    queries = [f"{name} group trip from {frm}", f"{name} backpacking group trip {mname}".strip(),
               f"{name} community trip join solo travellers"]
    seen, results = set(), []
    for rows in await asyncio.gather(*(web_search(q, 8) for q in queries)):
        for r in rows:
            url = r.get("href", "")
            host = urlparse(url).hostname or ""
            if not url or host in seen or any(d in url for d in SKIP_DOMAINS):
                continue
            blob = f"{r.get('title', '')} {r.get('body', '')}"
            if not TRIP_WORDS.search(blob) or name.lower() not in blob.lower() + url.lower():
                continue
            if BLOG_WORDS.search(r.get("title", "")) or "/blog" in url:  # articles about a trip aren't a trip
                continue
            seen.add(host)
            results.append(r)
    results = results[: limit + 6]
    pages = await asyncio.gather(*(_page_text(r["href"]) for r in results))
    # Keep only real group departures: the listing or its page must talk about groups/batches/backpacking.
    kept = [(r, pg) for r, pg in zip(results, pages)
            if GROUP_WORDS.search(f"{r.get('title', '')} {r.get('body', '')}") or GROUP_WORDS.search(pg[:20_000])]
    results, pages = [k[0] for k in kept], [k[1] for k in kept]
    trips: list[GroupTrip] = []
    for r, page in zip(results, pages):
        blob = f"{r.get('title', '')} {r.get('body', '')}"
        # Title/snippet price first; on the page trust only amounts labelled as a price (a bare ₹1500 is often a deposit)
        ps = prices(blob) or prices(page[:20_000], labelled_only=True)
        price = min(ps) if ps else None
        sched = SCHED_RE.findall(page[:20_000] + " " + blob)
        sched_txt = ", ".join(dict.fromkeys(a or b for a, b in sched))[:80] or None
        frm_m = FROM_RE.search(blob) or FROM_RE.search(page[:5000])
        trips.append(GroupTrip(
            title=clean(r.get("title", ""), 90), operator=_operator(r["href"]), url=r["href"],
            price_from_inr=price, duration=duration_of(blob) or duration_of(page[:15_000]),
            departs_from=frm_m.group(1).title() if frm_m else None, schedule=sched_txt,
            fits_budget=(price <= budget_pp) if (price and budget_pp) else None, snippet=clean(r.get("body", ""), 180),
        ))
    # Has a price and fits budget → has a price → rest; within each, cheaper first
    trips.sort(key=lambda t: (t.fits_budget is not True, t.price_from_inr is None, t.price_from_inr or 0))
    return trips[:limit]


INTEREST_QUERY = {
    "trekking": "best treks near {p}", "water": "water sports scuba kayaking in {p}", "beach": "best beaches in {p}",
    "nature": "waterfalls lakes nature spots near {p}", "sightseeing": "top places to visit in {p}",
    "culture": "temples heritage culture {p}", "adventure": "adventure activities paragliding rafting {p}",
    "food": "must try local food cafes {p}",
}


# A search for "top places in Kaza" also finds what a word means, a course or a song.
NOT_GUIDES = re.compile(r"youtube\.com|facebook\.com|pinterest\.|dictionary|thesaurus|merriam-webster|collinsdictionary|wiktionary|"
                        r"vocabulary\.com|britannica|translate\.|imdb\.|spotify\.|genius\.com|tophat\.com|coursera\.", re.I)
VISIT_WORDS = re.compile(r"things to do|places|attractions?|sightseeing|touris\w*|cafes?|restaurants?|food|temples?|monaster\w*|"
                         r"waterfalls?|lakes?|beach\w*|rafting|paragliding|kayak\w*|scuba|adventure|heritage|hik\w+", re.I)


def about_place(hits: list[dict], place: str, region: str = "") -> list[dict]:
    """The search results that really are about visiting the place, without singers, apps and dictionaries.
    `region`: the state the trip is in, for a place that doesn't say its own."""
    place = place if "," in place or not region else f"{place}, {region}"
    keep = []
    for h in hits:
        url, text = str(h.get("href") or h.get("url") or ""), f"{h.get('title')} {h.get('body') or h.get('snippet') or ''}"
        if is_guide(text, url, place) and not NOT_TRAVEL.search(text):
            keep.append(h)
    return keep


def is_guide(text: str, url: str, place: str) -> bool:
    """A page about visiting the place: it names it, and says where it is or what a visitor does there."""
    if NOT_GUIDES.search(urlparse(url).hostname or "") or not mentions(f"{text} {url.replace('-', ' ')}", place):
        return False
    region = place.split(",")[1].strip() if "," in place else ""
    return bool(region and mentions(text, region) or TRAVEL_WORDS.search(text) or VISIT_WORDS.search(text))


async def activity_web(place: str, interests: list[str], per_interest: int = 4) -> list[WebFind]:
    wanted = [i for i in interests if i in INTEREST_QUERY] or ["sightseeing"]
    batches = await asyncio.gather(*(web_search(INTEREST_QUERY[i].format(p=in_region(place)), 8) for i in wanted))
    out: list[WebFind] = []
    seen: set[str] = set()  # one page often answers two interests: list it once
    for interest, rows in zip(wanted, batches):
        n, hosts = 0, set()
        for r in rows:
            url = r.get("href", "")
            host = urlparse(url).hostname or ""
            blob = f"{r.get('title', '')} {r.get('body', '')}"
            if not url or host in hosts or url in seen or not is_guide(blob, url, place):
                continue
            seen.add(url)
            hosts.add(host)  # one result per site per interest
            ps = prices(blob, lo=200)
            out.append(WebFind(interest=interest, title=clean(r.get("title", ""), 100), url=url,
                               snippet=clean(r.get("body", ""), 200), price_from_inr=min(ps) if ps else None))
            n += 1
            if n >= per_interest:
                break
    return out


async def social_insights(place: str) -> dict[str, list[Insight]]:
    ig, x, rd = await asyncio.gather(instagram_insights(place), x_insights(place), reddit_insights(place))
    return {"instagram": ig, "x": x, "reddit": rd}
