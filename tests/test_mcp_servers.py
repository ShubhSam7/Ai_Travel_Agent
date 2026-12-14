"""Start each real server process and talk MCP to it over stdio — the way agents will."""

import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVERS = {
    "weather": {"weather_forecast", "season_fit", "best_months"},
    "geo": {"locate", "road_route", "nearby_attractions", "destination_guide", "metro"},
    "research": {"social_insights", "reddit_tips", "group_trips", "activity_web", "web_search"},
    "stays": {"find_stays", "booking_links", "estimate_stay_cost"},
    "rail": {"search_stations", "stations_near", "trains_between"},
}


@pytest.mark.parametrize("name", SERVERS)
async def test_server_lists_tools(name):
    params = StdioServerParameters(command=sys.executable, args=["-m", f"mcp_servers.{name}.server"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = (await session.list_tools()).tools
    assert {t.name for t in tools} == SERVERS[name]
    assert all(t.description for t in tools)


async def test_stays_booking_links_tool_call():
    params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_servers.stays.server"])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        res = await session.call_tool("booking_links", {"place": "Goa", "checkin": "2027-12-10", "checkout": "2027-12-14"})
    assert not res.is_error
    assert "airbnb.co.in/s/Goa" in res.content[0].text  # plain dict returns arrive as JSON text
