"""Keyless Reddit module: search filtering, .json parsing, failure handling, and the Gemini prompt."""

from __future__ import annotations

import asyncio

import pytest
import requests

from mcp_servers.research import logic, reddit

THREAD = "https://www.reddit.com/r/JapanTravel/comments/abc123/kyoto_5_days"


def listing(*bodies: str, kinds: tuple[str, ...] = ()) -> list:
    kinds = kinds or ("t1",) * len(bodies)
    return [
        {"data": {"children": [{"data": {"title": "Kyoto in 5 days", "subreddit": "JapanTravel", "selftext": "Plan?", "score": 9}}]}},
        {"data": {"children": [{"kind": k, "data": {"body": b, "score": 5, "author": "u1", "created_utc": 1_700_000_000,
                                                     "permalink": f"/r/JapanTravel/comments/abc123/x/c{i}/"}}
                               for i, (k, b) in enumerate(zip(kinds, bodies))]}},
    ]


class Resp:
    def __init__(self, status: int, data=None):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    s = reddit.get_settings()
    monkeypatch.setattr(s, "serpapi_api_key", None)
    monkeypatch.setattr(s, "scrapecreators_api_key", None)
    monkeypatch.setattr(reddit, "DELAY", 0)


def test_search_keeps_only_threads(monkeypatch):
    monkeypatch.setattr(reddit, "_ddg", lambda q, n: [
        {"title": "Kyoto in 5 days : r/JapanTravel", "url": THREAD + "/?utm=1", "snippet": "Fushimi Inari at dawn"},
        {"title": "dup", "url": THREAD},
        {"title": "r/JapanTravel", "url": "https://www.reddit.com/r/JapanTravel/"},
        {"title": "Blog", "url": "https://example.com/comments/1"},
    ])
    assert reddit.search_reddit_urls("kyoto", 5) == [{"title": "Kyoto in 5 days", "url": THREAD, "snippet": "Fushimi Inari at dawn"}]


def test_search_prefers_serpapi(monkeypatch):
    monkeypatch.setattr(reddit.get_settings(), "serpapi_api_key", "k")
    monkeypatch.setattr(reddit, "_serpapi", lambda q, k: [{"title": "S", "url": THREAD}])
    monkeypatch.setattr(reddit, "_ddg", lambda q, n: pytest.fail("ddg should not run"))
    assert reddit.search_reddit_urls("serp q", 5)[0]["url"] == THREAD


def test_fetch_parses_and_skips_junk(monkeypatch):
    seen = {}

    def get(url, **kw):
        seen.update(url=url, ua=kw["headers"]["User-Agent"], timeout=kw["timeout"])
        return Resp(200, listing("Go to Fushimi Inari at 7am", "[deleted]", "", "more", "Skip Kinkakuji",
                                 kinds=("t1", "t1", "t1", "more", "t1")))

    monkeypatch.setattr(reddit.requests, "get", get)
    t = reddit.fetch_reddit_thread(THREAD + "/?share=1", max_comments=10)
    assert seen == {"url": THREAD + ".json", "ua": reddit.USER_AGENT, "timeout": 10}
    assert (t["title"], t["subreddit"], t["selftext"]) == ("Kyoto in 5 days", "JapanTravel", "Plan?")
    assert [c["body"] for c in t["comments"]] == ["Go to Fushimi Inari at 7am", "Skip Kinkakuji"]


@pytest.mark.parametrize("fail", [Resp(429), Resp(403), requests.Timeout("slow")])
def test_fetch_returns_none_on_failure(monkeypatch, fail):
    def get(url, **kw):
        if isinstance(fail, Exception):
            raise fail
        return fail

    monkeypatch.setattr(reddit.requests, "get", get)
    assert reddit.fetch_reddit_thread(THREAD.replace("abc123", f"f{id(fail)}")) is None


def test_tips_prompt_has_sources_and_rules(monkeypatch):
    prompts = []
    monkeypatch.setattr(reddit, "_gemini", lambda p: prompts.append(p) or "## Must-Do\n- Nara day trip. [Source](u)")
    t = {"title": "Kyoto", "subreddit": "JapanTravel", "url": THREAD, "selftext": "x" * 5000,
         "comments": [{"body": "Do a Nara day trip", "score": 4}]}
    out = reddit.extract_reddit_tips("kyoto tips", [t])
    assert out.startswith("## Must-Do")
    p = prompts[0]
    assert THREAD in p and "Do a Nara day trip" in p and "[Source](url)" in p and "ONLY" in p
    assert "x" * 1201 not in p  # post body is truncated
    assert "no tips" in reddit.extract_reddit_tips("q", [])


def test_planner_insights_from_threads(monkeypatch):
    monkeypatch.setattr(reddit, "search_reddit_urls", lambda q, n: [{"title": "Gokarna", "url": THREAD}])
    monkeypatch.setattr(reddit, "fetch_threads", lambda urls, max_comments: [{
        "title": "Gokarna", "url": THREAD, "comments": [
            {"body": "Stay at Om beach, the hostels there are cheap and the sunset trek to Half Moon is a must do.",
             "score": 12, "author": "a", "created_utc": 1_700_000_000, "permalink": "/r/x/comments/1/y/c1/"},
            {"body": "lol", "score": 50}]}])
    ins = asyncio.run(logic.reddit_insights("Gokarna, Karnataka, test-only"))
    assert len(ins) == 1 and ins[0].source == "reddit" and ins[0].engagement == 12
    assert ins[0].source_url == "https://www.reddit.com/r/x/comments/1/y/c1/" and ins[0].posted == "2023-11-14"


async def test_tips_come_from_search_snippets_when_reddit_cant_be_read(monkeypatch):
    """On cloud servers Reddit refuses thread pages (and the paid fallback may be out of credits):
    the search engine's excerpt of each thread still gives sourced tips."""
    from mcp_servers.research import logic

    found = [
        {"title": "Visited Shoja and Jibhi", "url": "https://www.reddit.com/r/india_tourism/comments/abc/visited",
         "snippet": "Mar 3, 2025 — Everything around Shoja and Jibhi can be done in 3 nights. Must visit Raghupur fort trek and Jalori pass early morning..."},
        {"title": "Need help planning Jibhi", "url": "https://www.reddit.com/r/SoloTravel_India/comments/def/help",
         "snippet": "Hi everyone, I'm planning a trip to Jibhi next month with friends, any suggestions on stays?"},
        {"title": "Short", "url": "https://www.reddit.com/r/x/comments/ghi/s", "snippet": "Too short."},
    ]
    monkeypatch.setattr(logic.reddit, "search_reddit_urls", lambda q, n=5: found)
    monkeypatch.setattr(logic.reddit, "fetch_threads", lambda urls, max_comments=10: [])
    tips = await logic.reddit_insights("Jibhi, Himachal Pradesh")
    assert [t.source_url for t in tips] == ["https://www.reddit.com/r/india_tourism/comments/abc/visited"]
    assert tips[0].text.startswith("Everything around Shoja") and tips[0].source == "reddit"  # date prefix stripped


async def test_snippets_also_used_when_threads_have_no_usable_comments(monkeypatch):
    from mcp_servers.research import logic

    found = [{"title": "Kasol tips", "url": "https://www.reddit.com/r/x/comments/k1/kasol",
              "snippet": "Don't stay in Kasol itself. Stay in Chalal and walk to Kasol, then go to Barshaini for the Kheerganga trek."}]
    thread = {"title": "Kasol tips", "url": found[0]["url"], "comments": [{"body": "lol", "score": 5}]}
    monkeypatch.setattr(logic.reddit, "search_reddit_urls", lambda q, n=5: found)
    monkeypatch.setattr(logic.reddit, "fetch_threads", lambda urls, max_comments=10: [thread])
    tips = await logic.reddit_insights("Kasol, Himachal Pradesh")
    assert len(tips) == 1 and tips[0].text.startswith("Don't stay in Kasol")


def test_cache_is_safe_across_threads(tmp_path):
    """Reddit research for several stops runs in worker threads at once, sharing one SQLite cache."""
    from concurrent.futures import ThreadPoolExecutor

    from mcp_servers.common.http import Cache

    c = Cache(tmp_path / "c.db")

    def work(i):
        for j in range(200):
            c.set(f"k{i}:{j}", {"v": j}, 60)
            assert c.get(f"k{i}:{j}") == {"v": j}
        return True

    with ThreadPoolExecutor(8) as pool:
        assert all(pool.map(work, range(8)))
