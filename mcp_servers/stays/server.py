"""stays-mcp: hotels, hostels, homestays, apartments and camps near a place, with price bands and booking links.

Run: uv run python -m mcp_servers.stays.server
"""

from __future__ import annotations

from datetime import date

from mcp.server.mcpserver import MCPServer

from mcp_servers.common.geocode import geocode

from . import logic

mcp = MCPServer("stays", instructions="Places to stay in India from OpenStreetMap with INR price bands and Airbnb/Booking/Google search links.")


@mcp.tool()
async def find_stays(place: str, radius_km: float = 5, kinds: list[str] | None = None, peak_season: bool = False, limit: int = 15) -> dict:
    """Stays near a place. kinds: hotel, hostel, guest_house, homestay, apartment, camp.
    Results mix kinds; price_per_night is an estimated INR band (raised when peak_season)."""
    p = await geocode(place)
    stays = await logic.find_stays(p, min(radius_km, 30), kinds, peak_season, min(limit, 40))
    return {"place": p.label, "stays": [s.model_dump(exclude_none=True) for s in stays],
            "note": "Prices are estimated bands; use booking_links for live rates.", "source": "OpenStreetMap contributors (ODbL)"}


@mcp.tool()
def booking_links(place: str, checkin: date, checkout: date, guests: int = 2) -> dict:
    """Pre-filled search links on Airbnb, Booking.com, Google Hotels and hostel sites for live prices."""
    if checkout <= checkin:
        raise ValueError("checkout must be after checkin")
    return logic.booking_links(place, checkin, checkout, guests)


@mcp.tool()
def estimate_stay_cost(kind: str, nights: int, rooms: int = 1, peak_season: bool = False) -> dict:
    """Total INR band for `nights` × `rooms` of a stay kind (hostel = per bed). Kinds also accept hotel_4, hotel_5."""
    return logic.estimate_stay_cost(kind, nights, rooms, peak_season).model_dump()


if __name__ == "__main__":
    mcp.run()
