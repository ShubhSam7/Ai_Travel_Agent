"""Local knowledge from people who've been there: Reddit (official API via PRAW), Instagram and X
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


NOT_TRAVEL = re.compile(r"\b(film|movie|trailer|song|album|cricket|ipl|election|mla|bjp|congress|box office|ott|netflix)\b", re.I)


BOILERPLATE = re.compile(r"^(a place for|welcome to r/|this subreddit|a community for|subreddit for)|\bsubreddit\b", re.I)


def looks_like_tip(text: str) -> bool:
    letters = [c for c in text if c.isalpha()][:80]  # judge the opening: shouty posts lead in caps
    shouting = letters and sum(c.isupper() for c in letters) / len(letters) > 0.6
    return len(text) >= 40 and not shouting and not BOILERPLATE.search(text.strip())


def relevant(text: str, place: str, min_hits: int = 1) -> bool:
    words = [w for w in re.split(r"[\s,]+", place.lower()) if len(w) > 3]
    hits = len(set(m.group(0).lower() for m in TRAVEL_WORDS.finditer(text)))
    return (hits >= min_hits and looks_like_tip(text) and not NOT_TRAVEL.search(text)
            and any(w in text.lower() for w in words))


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
    data = await _sc("/v1/twitter/search/posts", {"query": f"{name} trip"})  # long phrases match nothing
    out = []
    for t in (data or {}).get("posts", []):
        leg = t.get("legacy") or {}
        text = leg.get("full_text") or ""
        if not relevant(text, name, min_hits=2):  # X is noisy: demand two travel signals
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


# ------------------------------------------------------------------ Reddit (official API first)

SUBREDDITS = "IndiaTravel+india+travel+solotravel+backpacking+bangalore+mumbai+pune+delhi+Kerala+goa+HimachalPradesh+Uttarakhand"


def _praw_search(place: str, limit_posts: int, limit_comments: int) -> list[dict]:
    import praw  # local import: optional dependency path

    s = get_settings()
    reddit = praw.Reddit(client_id=s.reddit_client_id, client_secret=s.reddit_client_secret,
                         user_agent=s.reddit_user_agent, check_for_async=False)
    reddit.read_only = True
    rows: list[dict] = []
    name = place.split(",")[0].strip()
    for sub in reddit.subreddit(SUBREDDITS).search(f'"{name}"', sort="relevance", time_filter="all", limit=limit_posts):
        if sub.score < 3:
            continue
        sub.comment_sort = "top"
        sub.comments.replace_more(limit=0)
        for c in sub.comments[: limit_comments * 3]:
            if c.score >= 2 and len(c.body) > 60:
                rows.append({"text": c.body, "score": c.score, "url": f"https://www.reddit.com{c.permalink}",
                             "author": str(c.author) if c.author else None,
                             "posted": dt.datetime.fromtimestamp(c.created_utc, dt.UTC).date().isoformat(),
                             "thread": sub.title})
    return rows


async def reddit_insights(place: str, limit: int = 6) -> list[Insight]:
    s = get_settings()
    key = f"reddit:{place.lower()}"
    rows = _cached(key)
    if rows is None:
        rows = []
        if s.reddit_client_id and s.reddit_client_secret:
            try:
                rows = await asyncio.to_thread(_praw_search, place, 4, 4)
            except Exception as e:  # bad creds, API policy change, network
                log.warning("PRAW search failed: %s", e)
        if not rows:  # fallback: free web search finds threads (their snippets are real replies)…
            threads = [r for r in await web_search(f"site:reddit.com {place.split(',')[0]} trip tips", 6)
                       if "/comments/" in r["href"]]
            for t in threads[:4]:
                if len(t.get("body", "")) > 80:
                    rows.append({"text": t["body"], "score": None, "url": t["href"], "author": None, "posted": None,
                                 "thread": t["title"]})
            if threads:  # …and ScrapeCreators reads the top thread's comments (1 credit)
                data = await _sc("/v1/reddit/post/comments", {"url": threads[0]["href"], "sort": "top", "trim": "true"})
                for c in _flatten((data or {}).get("comments", [])):
                    body = c.get("body") or ""
                    if len(body) > 60 and (_num(c.get("score")) or 0) >= 1:
                        rows.append({"text": body, "score": _num(c.get("score")),
                                     "url": threads[0]["href"].rstrip("/") + f"/{c.get('id', '')}/",
                                     "author": c.get("author"), "posted": (c.get("created_at_iso") or "")[:10] or None,
                                     "thread": threads[0]["title"]})
        _store(key, rows, MONTH if rows else 86_400)
    out = [Insight(type=classify(r["text"]), place=place, text=clean(r["text"]), source="reddit", source_url=r["url"],
                   author=r.get("author"), engagement=r.get("score"), posted=r.get("posted"))
           for r in rows if TRAVEL_WORDS.search(r["text"]) and looks_like_tip(r["text"])]
    return dedupe(sorted(out, key=lambda i: -(i.engagement if i.engagement is not None else 0.5)))[:limit]


def _flatten(comments: list[dict]) -> list[dict]:
    out = []
    for c in comments or []:
        out.append(c)
        rep = c.get("replies")
        if isinstance(rep, dict):
            rep = (rep.get("data") or {}).get("children") or rep.get("comments") or []
        if isinstance(rep, list):
            out.extend(_flatten([r.get("data", r) for r in rep if isinstance(r, dict)]))
    return out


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


async def web_search(query: str, n: int = 8) -> list[dict]:
    key = f"ddg:{query.lower()}:{n}"
    if (hit := _cached(key)) is not None:
        return hit
    rows = await asyncio.to_thread(_ddg, query, n)
    _store(key, rows, WEEK if rows else 3600)
    return rows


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


async def activity_web(place: str, interests: list[str], per_interest: int = 4) -> list[WebFind]:
    name = place.split(",")[0].strip()
    wanted = [i for i in interests if i in INTEREST_QUERY] or ["sightseeing"]
    batches = await asyncio.gather(*(web_search(INTEREST_QUERY[i].format(p=name), 8) for i in wanted))
    out: list[WebFind] = []
    for interest, rows in zip(wanted, batches):
        n, hosts = 0, set()
        for r in rows:
            url = r.get("href", "")
            host = urlparse(url).hostname or ""
            if not url or host in hosts or any(d in url for d in ("youtube.com", "facebook.com", "pinterest.")):
                continue
            hosts.add(host)  # one result per site per interest
            blob = f"{r.get('title', '')} {r.get('body', '')}"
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
