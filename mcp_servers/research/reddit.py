"""Keyless Reddit research: find threads with a search engine, read them, then let Gemini write sourced tips.

No Reddit OAuth (no PRAW, no REDDIT_CLIENT_ID/SECRET):
  1. search_reddit_urls   SerpAPI Google search when SERPAPI_API_KEY is set (250 free searches a month),
                          else DuckDuckGo (`ddgs`). Keeps only real threads (`/comments/` in the URL).
  2. fetch_reddit_thread  Reddit's public `<thread>.json`. Some networks get a 403 ("blocked by network
                          security"), so when Reddit refuses and SCRAPECREATORS_API_KEY is set, the same
                          thread is read through ScrapeCreators (about 1 credit). Otherwise it returns None.
  3. extract_reddit_tips  Gemini turns the threads into grouped tips, each ending in `[Source](thread url)`,
                          using only what the threads say.

Searches are cached for 7 days and threads for 30, so asking again costs nothing.

CLI:  uv run python -m mcp_servers.research.reddit "5 day Kyoto itinerary tips"
"""

from __future__ import annotations

import json
import logging
import re
import sys
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import requests

from backend.app.config import get_settings
from mcp_servers.common.http import cache

log = logging.getLogger("research.reddit")

USER_AGENT = "travel_ai/1.0 (personal travel itinerary agent)"
TIMEOUT = 10
DELAY = 1.5  # seconds between thread fetches
WEEK, MONTH = 7 * 86_400, 30 * 86_400
SKIP_BODIES = {"", "[deleted]", "[removed]"}
_TITLE_JUNK = re.compile(r"^r/\w+ on Reddit:\s*|\s*:\s*r/\w+\s*$|\s*[-|:]\s*Reddit\s*$", re.I)
_THREAD = re.compile(r"^https?://(?:[a-z]+\.)?reddit\.com/r/[^/]+/comments/[a-z0-9]+", re.I)


def _cached(key: str) -> Any | None:
    return cache().get("reddit:" + key)


def _store(key: str, value: Any, ttl: float) -> None:
    cache().set("reddit:" + key, value, ttl)


# ------------------------------------------------------------------ 1. search

def _serpapi(query: str, key: str) -> list[dict]:
    # SerpAPI's Google returns nothing for `site:` queries, so ask for "<query> reddit" and filter the links.
    r = requests.get("https://serpapi.com/search.json",
                     params={"engine": "google", "q": f"{query} reddit", "api_key": key}, timeout=TIMEOUT)
    r.raise_for_status()
    return [{"title": o.get("title", ""), "url": o.get("link", ""), "snippet": o.get("snippet", "")}
            for o in r.json().get("organic_results", [])]


def _ddg(q: str, n: int) -> list[dict]:
    from ddgs import DDGS

    return [{"title": o.get("title", ""), "url": o.get("href", ""), "snippet": o.get("body", "")}
            for o in DDGS().text(q, max_results=max(n * 2, 10))]


def canonical(url: str) -> str:
    """Thread URL without query, fragment or trailing slash; always www.reddit.com."""
    p = urlsplit(url)
    return urlunsplit(("https", "www.reddit.com", p.path.rstrip("/"), "", ""))


def search_reddit_urls(query: str, max_results: int = 5) -> list[dict]:
    """[{title, url}] of Reddit discussion threads for `query`, best first."""
    q = f"site:reddit.com {query}"
    key = f"search2:{q.lower()}:{max_results}"  # v2: results keep the engine's snippet
    if (hit := _cached(key)) is not None:
        return hit
    serp_key = get_settings().serpapi_api_key
    engines = ([("serpapi", lambda: _serpapi(query, serp_key))] if serp_key else []) + [
        ("ddg", lambda: _ddg(q, max_results))]
    raw: list[dict] = []
    for name, run in engines:
        try:
            raw = run()
        except Exception as e:  # quota, network, ddg rate limit
            log.warning("%s search failed: %s", name, e)
        if raw:
            break
    out, seen = [], set()
    for r in raw:
        if "/comments/" not in r["url"] or not _THREAD.match(r["url"]):
            continue
        url = canonical(r["url"])
        if url not in seen:
            seen.add(url)
            out.append({"title": _TITLE_JUNK.sub("", r["title"]).strip(), "url": url, "snippet": r.get("snippet") or ""})
    out = out[:max_results]
    _store(key, out, WEEK if out else 3600)
    return out


# ------------------------------------------------------------------ 2. fetch

def _comment(c: dict) -> dict | None:
    body = (c.get("body") or "").strip()
    if body in SKIP_BODIES or c.get("author") in ("AutoModerator",):
        return None
    return {"body": body, "score": c.get("score"), "author": c.get("author"),
            "created_utc": c.get("created_utc"), "permalink": c.get("permalink")}


def parse_listing(data: list, url: str, max_comments: int) -> dict:
    """Reddit's `.json` reply ([post listing, comment listing]) → our thread dict."""
    post = data[0]["data"]["children"][0]["data"]
    comments = []
    for child in data[1]["data"]["children"]:
        if child.get("kind") != "t1":
            continue
        if (c := _comment(child["data"])) is not None:
            comments.append(c)
        if len(comments) >= max_comments:
            break
    return {"title": post.get("title", ""), "subreddit": post.get("subreddit", ""), "url": url,
            "selftext": (post.get("selftext") or "").strip(), "score": post.get("score"), "comments": comments}


def _via_reddit(url: str, max_comments: int) -> dict | None:
    try:
        r = requests.get(url + ".json", params={"limit": max_comments * 2, "sort": "top", "raw_json": 1},
                         headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    except requests.RequestException as e:
        log.info("reddit fetch failed for %s: %s", url, e)
        return None
    if r.status_code != 200:
        log.info("reddit returned %s for %s%s", r.status_code, url, " (rate limited)" if r.status_code == 429 else "")
        return None
    try:
        return parse_listing(r.json(), url, max_comments)
    except (ValueError, KeyError, IndexError, TypeError) as e:
        log.info("unexpected reddit json for %s: %s", url, e)
        return None


def _via_scrapecreators(url: str, max_comments: int) -> dict | None:
    key = get_settings().scrapecreators_api_key
    if not key:
        return None
    try:
        r = requests.get("https://api.scrapecreators.com/v1/reddit/post/comments",
                         params={"url": url, "trim": "true"}, headers={"x-api-key": key}, timeout=60)
    except requests.RequestException as e:
        log.info("scrapecreators fetch failed for %s: %s", url, e)
        return None
    if r.status_code != 200:
        log.info("scrapecreators returned %s for %s", r.status_code, url)
        return None
    d = r.json()
    post = d.get("post") or {}
    comments = [c for c in (_comment(x) for x in d.get("comments") or []) if c]
    comments.sort(key=lambda c: -(c["score"] or 0))
    return {"title": post.get("title", ""), "subreddit": post.get("subreddit", ""), "url": url,
            "selftext": (post.get("selftext") or "").strip(), "score": post.get("score"),
            "comments": comments[:max_comments]}


def fetch_reddit_thread(url: str, max_comments: int = 10) -> dict | None:
    """{title, subreddit, url, selftext, score, comments:[{body, score, author, ...}]} or None."""
    url = canonical(url)
    key = f"thread:{url}:{max_comments}"
    if (hit := _cached(key)) is not None:
        return hit
    thread = _via_reddit(url, max_comments) or _via_scrapecreators(url, max_comments)
    if thread:
        _store(key, thread, MONTH)
    return thread


def fetch_threads(urls: list[str], max_comments: int = 10) -> list[dict]:
    """Fetch several threads, pausing DELAY seconds between network calls (cache hits don't wait)."""
    out: list[dict] = []
    for i, url in enumerate(urls):
        cached = _cached(f"thread:{canonical(url)}:{max_comments}") is not None
        if i and not cached:
            time.sleep(DELAY)
        if (t := fetch_reddit_thread(url, max_comments)) is not None:
            out.append(t)
    return out


# ------------------------------------------------------------------ 3. Gemini tips

PROMPT = """You turn Reddit threads into travel tips for this request: "{query}".

Rules:
- Use ONLY facts, places, timings, prices and advice that are written in the threads below. Never add your own knowledge.
- Each tip is 1-2 short, specific sentences.
- Group tips under these Markdown headings, leaving out any heading with no tips:
  ## Must-Do
  ## Food & Neighborhoods
  ## Logistics & Transit
  ## Mistakes to Avoid
- End every tip with the exact URL of the thread it came from, as [Source](url).
- Merge advice repeated across threads into one tip (cite the first thread).
- If the threads have nothing useful for the request, say so plainly in one sentence instead of making tips up.

Threads:
{threads}"""


def format_threads(threads: list[dict], body_chars: int = 1200, comment_chars: int = 600) -> str:
    parts = []
    for i, t in enumerate(threads, 1):
        lines = [f"### Thread {i}: {t['title']}", f"Subreddit: r/{t['subreddit']}", f"URL: {t['url']}"]
        if t.get("selftext"):
            lines.append(f"Post: {t['selftext'][:body_chars]}")
        for c in t.get("comments", []):
            lines.append(f"- Comment ({c.get('score') or 0} points): {c['body'][:comment_chars]}")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def _gemini(prompt: str) -> str:
    s = get_settings()
    if not s.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not set in .env")
    import litellm

    resp = litellm.completion(model=s.gemini_model, api_key=s.gemini_api_key, drop_params=True,
                              messages=[{"role": "user", "content": prompt}])
    return resp.choices[0].message.content or ""


def extract_reddit_tips(user_query: str, threads: list[dict]) -> str:
    """Markdown tips grouped by category, each ending in [Source](thread url)."""
    if not threads:
        return "I couldn't read any Reddit threads for this, so there are no tips to share."
    key = f"tips:{user_query.lower()}:" + json.dumps(sorted(t["url"] for t in threads))
    if (hit := _cached(key)) is not None:
        return hit
    text = _gemini(PROMPT.format(query=user_query, threads=format_threads(threads))).strip()
    if text:
        _store(key, text, WEEK)
    return text


def reddit_tips(query: str, max_threads: int = 4, max_comments: int = 10) -> dict:
    """Search → fetch → summarise. Returns the tips plus the threads they came from."""
    found = search_reddit_urls(query, max_threads)
    threads = fetch_threads([f["url"] for f in found], max_comments)
    titles = {f["url"]: f["title"] for f in found}
    for t in threads:  # deleted posts keep their comments but lose the title
        if not t["title"] or t["title"].startswith("[deleted"):
            t["title"] = titles.get(t["url"], "")
    threads = [t for t in threads if t["comments"] or t["selftext"]]
    return {"query": query, "tips": extract_reddit_tips(query, threads),
            "threads": [{"title": t["title"], "subreddit": t["subreddit"], "url": t["url"],
                         "comments_read": len(t["comments"])} for t in threads]}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    q = " ".join(sys.argv[1:]) or "5 day Kyoto itinerary tips"
    res = reddit_tips(q)
    print(f"\nThreads read ({len(res['threads'])}):")
    for t in res["threads"]:
        print(f"  r/{t['subreddit']}: {t['title']} ({t['comments_read']} comments) {t['url']}")
    print("\n" + res["tips"])
