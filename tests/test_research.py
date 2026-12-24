import httpx
import respx

from backend.app.models import InsightType
from mcp_servers.research import logic as r


def test_classify():
    assert r.classify("Beware of touts who overcharge at the jetty") is InsightType.scam
    assert r.classify("Avoid the Om beach rocks at high tide") is InsightType.warning
    assert r.classify("Half Moon beach is a hidden gem, less crowded") is InsightType.hidden_gem
    assert r.classify("Shacks cost about Rs 800 a night") is InsightType.budget
    assert r.classify("Try the fish thali at a local restaurant") is InsightType.food


def test_relevance_filters_non_travel_posts():
    assert not r.relevant("#Lover - Beautiful film on the Gokarna shore line", "Gokarna", 2)
    assert r.relevant("Gokarna trip: best beach for sunset is Kudle", "Gokarna", 2)
    assert not r.relevant("Great beach trip to Goa", "Gokarna")


def test_prices_duration_schedule():
    assert r.prices("Packages from ₹5,499 per person, deposit Rs. 1000") == [5499]
    assert r.prices("Water sports ₹569", lo=200) == [569]
    assert r.prices("Book now, starting at ₹4,999 only. Advance ₹1500", labelled_only=True) == [4999]
    assert r.duration_of("Gokarna Backpacking Trip (2N/3D)") == "2N/3D"
    assert r.duration_of("3 Days 2 Nights trip") == "2N/3D"


def test_clean_strips_hashtag_walls_and_links():
    assert r.clean("Sunset at Kudle 🌅 https://x.co/a #gokarna #travel #beach #india") == "Sunset at Kudle 🌅"


async def test_group_trips_ranks_budget_fits_first(monkeypatch):
    rows = [
        {"title": "Gokarna Backpacking Trip 2N/3D from Pune", "href": "https://a-trips.example/gokarna", "body": "Group trip starting ₹6,999"},
        {"title": "Gokarna group tour", "href": "https://b-tours.example/g", "body": "Weekend group trip from Pune ₹3,499"},
        {"title": "Gokarna on Reddit", "href": "https://www.reddit.com/r/x/comments/1", "body": "trip ₹100"},
        {"title": "Goa beach party", "href": "https://c.example/goa", "body": "group trip ₹2,000"},
    ]

    async def fake_search(q, n=8):
        return rows

    async def fake_page(url):
        return "Departures every Friday"

    monkeypatch.setattr(r, "web_search", fake_search)
    monkeypatch.setattr(r, "_page_text", fake_page)
    trips = await r.group_trips("Gokarna", "Pune", 11, 5000)
    assert [t.operator for t in trips] == ["B Tours", "A Trips"]  # reddit & off-destination dropped; fits first
    assert trips[0].fits_budget is True and trips[1].fits_budget is False
    assert trips[1].duration == "2N/3D" and trips[0].schedule == "every Friday"


@respx.mock
async def test_instagram_parsing_and_credit_tracking(monkeypatch):
    monkeypatch.setattr(r, "get_settings", lambda: type("S", (), {"scrapecreators_api_key": "k", "social_min_credits": 10})())
    respx.get(r.SC_BASE + "/v1/instagram/search/hashtag").mock(return_value=httpx.Response(200, json={
        "credits_remaining": 42, "posts": [
            {"caption": "Gokarna trip: 10 beaches to visit, Paradise beach trek is a must! #a #b #c",
             "url": "https://www.instagram.com/reel/X/", "like_count": "3996", "taken_at": "2026-03-13T11:25:57Z",
             "owner": {"username": "traveller"}},
            {"caption": "Buy my course", "url": "u", "like_count": "10", "owner": {}},
        ]}))
    out = await r.instagram_insights("Gokarna")
    assert len(out) == 1 and out[0].engagement == 3996 and out[0].author == "traveller" and out[0].posted == "2026-03-13"
    assert r._credits["remaining"] == 42


async def test_no_key_means_no_social_calls(monkeypatch):
    monkeypatch.setattr(r, "get_settings", lambda: type("S", (), {"scrapecreators_api_key": None})())
    assert await r.instagram_insights("Gokarna") == []


def test_noise_filters():
    assert not r.looks_like_tip("A place for all solo travellers to discuss tips and experiences of Gokarna trips")
    assert not r.looks_like_tip("DHANVEER OWNED ZINGBUS MG GLIDERZ AC SLEEPER RUNNING TO GOKARNA BEACH TRIP")
    assert r.looks_like_tip("Go to Kudle beach for sunset, shacks there cost about 800 a night")
    assert r.BLOG_WORDS.search("Solo Trip to Karnataka: Gokarna, Hampi and Real Costs 2026")
    assert not r.BLOG_WORDS.search("Gokarna Backpacking Trip 2N/3D | Bhatakna")


async def test_web_search_drops_relative_redirect_links(monkeypatch):
    from mcp_servers.research import logic

    rows = [{"title": "Tawang group trip", "href": "/go/v1/Afi8jFkZDNWSayEi2AG7", "body": ""},
            {"title": "Tawang backpacking batch", "href": "https://example-treks.in/tawang", "body": ""}]
    monkeypatch.setattr(logic, "_ddg", lambda q, n: rows)
    out = await logic.web_search("tawang group trip")
    assert [r["href"] for r in out] == ["https://example-treks.in/tawang"]


async def test_searches_name_the_region_and_drop_results_about_somewhere_else(monkeypatch):
    from mcp_servers.research import logic

    asked = []

    async def fake_search(q, n=8):
        asked.append(q)
        return [{"title": "Things to do in Kaza", "href": "https://a.example/x", "body": "Monasteries"},
                {"title": "Best places in Himachal Pradesh", "href": "https://b.example/y", "body": "Shimla and more"},
                {"title": "Kazakhstan travel guide", "href": "https://c.example/z", "body": "Almaty"}]

    monkeypatch.setattr(logic, "web_search", fake_search)
    finds = await logic.activity_web("Kaza, Himachal Pradesh", ["sightseeing"])
    assert asked == ["top places to visit in Kaza Himachal Pradesh"]
    assert [f.title for f in finds] == ["Things to do in Kaza"]
    assert not logic.relevant("Amazing trip and trek in Himachal Pradesh, stay at a lovely homestay", "Kaza, Himachal Pradesh")
