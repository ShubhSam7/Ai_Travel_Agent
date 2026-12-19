"""The 3D atlas: where every place on the chosen routes is, real road lines, and photos of the right place."""

import httpx
import respx

from backend.app import atlas, gateways
from backend.app.models import CostBand, Leg, Mode, RouteOption, StopPlan, TravelLeg, TripPlan, TripRequest
from mcp_servers.common import photos
from mcp_servers.common.geocode import Place

C = CostBand(low_inr=1, high_inr=1)


def leg(mode, a, b):
    return Leg(mode=mode, from_place=a, to_place=b, cost=C)


def plan(*legs):
    return TripPlan(request=TripRequest(origin="Lalitpur", destination="Jibhi"), destination="Jibhi",
                    stops=[StopPlan(name="Jibhi, Himachal Pradesh", lat=31.5866, lon=77.3618, nights=2)],
                    legs=[TravelLeg(from_name="Lalitpur, Uttar Pradesh", to_name="Jibhi, Himachal Pradesh", options=[RouteOption(label="Cheapest", legs=list(legs))]),
                          TravelLeg(from_name="Jibhi, Himachal Pradesh", to_name="Lalitpur, Uttar Pradesh", options=[])])


@respx.mock
async def test_places_without_codes_take_their_neighbours_position():
    respx.get(url__startswith="https://router.project-osrm.org").mock(return_value=httpx.Response(200, json={"routes": [
        {"distance": 227800, "duration": 1, "geometry": {"coordinates": [[76.39, 30.63], [76.9, 31.1], [77.36, 31.59]]}}]}))
    out = await atlas.atlas(plan(leg(Mode.train, "Lalitpur (LAR)", "Sirhind Jn (SIR)"), leg(Mode.bus, "Sirhind Jn", "Jibhi, Himachal Pradesh")),
                            {"name": "Lalitpur", "lat": 24.69, "lon": 78.42})
    train, bus, back = out["segments"]
    assert (train["from"], train["to"], bus["from"]) == ("Lalitpur", "Sirhind", "Sirhind")
    assert bus["a"] == train["b"] and abs(bus["a"][1] - 30.6) < 0.2  # the bus leaves from the station
    assert bus["b"] == (77.3618, 31.5866) and bus["km"] == 227.8 and len(bus["path"]) == 3 and "path" not in train
    assert back["mode"] is None and back["b"] == (78.42, 24.69)  # no route found: still drawn home
    assert out["complete"]


@respx.mock
async def test_flights_use_airports_and_a_failed_road_is_not_an_error():
    respx.get(url__startswith="https://router.project-osrm.org").mock(return_value=httpx.Response(503))
    out = await atlas.atlas(plan(leg(Mode.bus, "Lalitpur, Uttar Pradesh", "Bhopal Airport"), leg(Mode.flight, "Bhopal (BHO)", "Chandigarh (IXC)"),
                                 leg(Mode.bus, "Chandigarh Airport", "Jibhi, Himachal Pradesh")), {"name": "Lalitpur", "lat": 24.69, "lon": 78.42})
    bus, fly, up = out["segments"][:3]
    assert fly["a"] == (77.337, 23.287) == bus["b"] and up["a"] == fly["b"] and fly["from"] == "Bhopal"
    assert "path" not in bus and not out["complete"]


def test_simplify_keeps_bends_near_stops_only():
    line = [(77 + i * 0.001, 31 + (0.001 if i % 2 else 0)) for i in range(400)]
    assert len(atlas.simplify(line, [(77.1, 31.0)])) > 340 and len(atlas.simplify(line, [])) == 2


def test_hubs_around_a_small_town():
    out = gateways.around(Place("Lalitpur", 24.69, 78.42, "Uttar Pradesh", "IN"))
    assert [g["city"] for g in out] == ["Jhansi", "Bhopal"] and gateways.around(Place("Pune", 18.52, 73.86, "Maharashtra", "IN")) == []


def _file(title, lic="CC BY-SA 4.0", w=4000, h=2600, mime="image/jpeg"):
    return {"title": title, "imageinfo": [{"width": w, "height": h, "mime": mime, "url": "u", "thumburl": "thumb", "descriptionurl": "page",
            "extmetadata": {"LicenseShortName": {"value": lic}, "Artist": {"value": "<a>Asha</a>"}}}]}


@respx.mock
async def test_photo_is_of_the_place_free_to_use_and_credited():
    def wiki(request):
        q = request.url.params
        if q.get("generator") == "search":
            return httpx.Response(200, json={"query": {"pages": {"1": {"index": 1, "title": "Dapoli", "pageimage": "Dapoli_map.jpg"},
                                                                 "2": {"index": 2, "title": "Harnai", "pageimage": "Harnai_fort.jpg"}}}})
        if q.get("list") == "search":
            return httpx.Response(200, json={"query": {"search": [{"title": t} for t in ("File:Elsewhere.jpg", "File:Dapoli all rights.jpg", "File:Dapoli beach.jpg")]}})
        files = {"File:Dapoli_map.jpg": _file("File:Dapoli map.jpg"), "File:Dapoli all rights.jpg": _file("File:Dapoli all rights.jpg", "Fair use"),
                 "File:Dapoli beach.jpg": _file("File:Dapoli beach.jpg")}
        asked = q["titles"].split("|")
        assert "File:Harnai_fort.jpg" not in asked and "File:Elsewhere.jpg" not in asked  # another place's photo
        return httpx.Response(200, json={"query": {"normalized": [{"from": "File:Dapoli_map.jpg", "to": "File:Dapoli map.jpg"}],
                                                   "pages": {str(i): files[f] for i, f in enumerate(asked)}}})
    respx.get(url__regex=r"https://(en|commons)\.wiki.*").mock(side_effect=wiki)
    assert await photos.photo("Dapoli, Maharashtra") == {"src": "thumb", "title": "Dapoli beach", "by": "Asha", "license": "CC BY-SA 4.0", "page": "page"}


@respx.mock
async def test_photo_outage_is_not_remembered_as_no_photo():
    respx.get(url__regex=r"https://(en|commons)\.wiki.*").mock(return_value=httpx.Response(403))
    assert await photos.photo("Dapoli, Maharashtra") is None
    assert photos.cache().get("photo2:dapoli maharashtra") is None
