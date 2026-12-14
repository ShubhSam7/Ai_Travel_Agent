"""research-mcp: what travellers say (Reddit, Instagram, X), group trips you can join, and web finds per interest.

Run: uv run python -m mcp_servers.research.server
"""

from __future__ import annotations

import asyncio

from mcp.server.mcpserver import MCPServer

from . import logic, reddit

mcp = MCPServer("research", instructions="Traveller knowledge for Indian destinations: Reddit (keyless search + public threads, summarised by Gemini), Instagram and X posts, joinable group trips, and web results per interest. Social calls cost API credits and are cached for 30 days.")


@mcp.tool()
async def social_insights(place: str) -> dict:
    """Recent tips, warnings, hidden gems and food picks about a place from Reddit, Instagram and X,
    each with source link, author, likes/upvotes and date."""
    res = await logic.social_insights(place)
    return {k: [i.model_dump(exclude_none=True) for i in v] for k, v in res.items()} | {"credits_remaining": logic._credits["remaining"]}


@mcp.tool()
async def reddit_tips(query: str, max_threads: int = 4) -> dict:
    """Search Reddit for `query` (e.g. "5 day Kyoto itinerary tips"), read the top threads and return
    Gemini-written tips grouped as Must-Do / Food & Neighborhoods / Logistics & Transit / Mistakes to Avoid.
    Every tip ends with its [Source](thread url); nothing is added that the threads don't say."""
    return await asyncio.to_thread(reddit.reddit_tips, query, max_threads)


@mcp.tool()
async def group_trips(destination: str, origin: str, month: int | None = None, budget_per_person_inr: int | None = None) -> dict:
    """Group / community trips to join with other travellers (strangers), with price-from, duration,
    schedule and whether it fits the per-person budget. Prices are read from the operator pages; verify there."""
    trips = await logic.group_trips(destination, origin, month, budget_per_person_inr)
    return {"trips": [t.model_dump(exclude_none=True) for t in trips]}


@mcp.tool()
async def activity_web(place: str, interests: list[str]) -> dict:
    """Web results (guides, operators, prices) for each interest: trekking, water, beach, nature,
    sightseeing, culture, adventure, food."""
    return {"finds": [f.model_dump(exclude_none=True) for f in await logic.activity_web(place, interests)]}


@mcp.tool()
async def web_search(query: str, n: int = 8) -> dict:
    """Free web search (DuckDuckGo), cached for a week."""
    return {"results": await logic.web_search(query, min(n, 20))}


if __name__ == "__main__":
    mcp.run()
