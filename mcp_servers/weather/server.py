"""weather-mcp: forecast, climate normals and season/monsoon fit for Indian destinations.

Run (stdio, for agents):   uv run python -m mcp_servers.weather.server
Inspect manually:          npx @modelcontextprotocol/inspector uv run python -m mcp_servers.weather.server
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from . import logic

mcp = MCPServer("weather", instructions="Weather, climate normals and season/monsoon fit for Indian destinations.")


@mcp.tool()
async def weather_forecast(place: str, days: int = 7) -> dict:
    """Daily forecast (up to 16 days): max/min °C, rain mm and rain chance for a place in India."""
    p = await logic.geocode(place)
    return {"place": p.name, "state": p.state, "days": await logic.forecast(p, days)}


@mcp.tool()
async def season_fit(place: str, month: int, interests: list[str] | None = None) -> dict:
    """Is `month` (1-12) a good time to visit `place`? Returns a 0-10 score, label and reasons,
    combining 5-year climate normals with curated monsoon/closure rules for the given interests
    (e.g. ["trekking", "water sports"])."""
    if not 1 <= month <= 12:
        raise ValueError("month must be 1-12")
    p = await logic.geocode(place)
    try:
        normals = await logic.month_normals(p, month)
    except (RuntimeError, ValueError, KeyError):
        normals = None  # still answer from curated rules
    return logic.score_season(p, month, normals, interests or []).model_dump()


@mcp.tool()
async def best_months(place: str, interests: list[str] | None = None) -> dict:
    """Rank all 12 months for `place` using curated rules only (fast, no climate download)."""
    p = await logic.geocode(place)
    verdicts = [logic.score_season(p, m, None, interests or []) for m in range(1, 13)]
    return {"place": p.label, "months": [
        {"month": v.month, "score": v.score, "label": v.label, "reasons": v.reasons}
        for v in sorted(verdicts, key=lambda v: -v.score)
    ]}


if __name__ == "__main__":
    mcp.run()
