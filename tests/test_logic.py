"""Offline tests: rules, and what happens when sources fail. Run: python -m pytest"""
import asyncio
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))
import app as web
import common
import nearby

SHOP = {"elements": [{"type": "node", "id": 1, "lat": 10.001, "lon": 10.0, "tags": {"amenity": "pharmacy", "name": "Real Shop"}}]}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for cache in (nearby.places_cache, nearby.geocode_cache):
        cache.items.clear()
    nearby.paused_until.clear()


def fake(replies):
    """Stand-in for fetch_json. A SourceError in the table is raised, anything else is returned."""
    async def fetch(url, *, name, **kwargs):
        reply = replies.get(name, common.SourceError(f"{name} is down"))
        if isinstance(reply, Exception):
            raise reply
        return reply
    return fetch


@pytest.mark.parametrize("text,label,place,radius", [
    ("pharmacies near me", "Pharmacies", "", None),
    ("I have a toothache", "Dentists", "", None),
    ("pain in my tooth", "Dentists", "", None),
    ("my phone screen is broken", "Mobile phone shops", "", None),
    ("dentist in Adelaide within 2 km", "Dentists", "adelaide", 2000),
    ("best biryani near me in Lucknow", "Restaurants", "lucknow", None),
    ("coffee within 500m", "Cafes", "", 500),
    ("restaurants in the evening", "Restaurants", "", None),
])
def test_understand(text, label, place, radius):
    got = nearby.understand(text)
    assert (got["label"], got["place"], got["radius"]) == (label, place, radius)


def test_understand_keeps_names_hindi_and_admits_limits():
    assert nearby.understand("apollo pharmacy")["words"] == "apollo"
    assert nearby.understand("दवा")["words"] == "दवा"
    assert "no ratings" in nearby.understand("best cafe")["notes"][0]


def test_distance():
    assert 1_140_000 < nearby.distance_m(28.6139, 77.2090, 19.0760, 72.8777) < 1_160_000  # Delhi to Mumbai


def test_user_text_cannot_change_the_map_query(monkeypatch):
    sent = []
    async def fetch(url, *, name, data=None, **kwargs):
        sent.append(data["data"] if data else "")
        return {"elements": [], "features": []}
    monkeypatch.setattr(nearby, "fetch_json", fetch)
    asyncio.run(nearby._by_words({"tags": [], "words": 'x"];out;node[.*'}, 1, 1, 500))
    query = max(sent, key=len)
    assert '"shop"="x_out_node"' in query and query.count('"') == 4 * len(nearby.BUSINESS_KEYS)


@pytest.mark.parametrize("lat,lon,expected", [
    (28.6, 77.2, "api-as"), (-34.9, 138.6, "api-oc"), (-36.8, 174.8, "api-oc"), (51.5, -0.1, "api"), (40.7, -74, "api-na"),
    (19.4, -99.1, "api-na"), (18.5, -69.9, "api-ca"), (4.7, -74.1, "api-sa"), (-1.3, 36.8, "api-af"), (30, 31.2, "api-af"),
    (25.2, 55.3, "api-as"), (1.35, 103.8, "api-as"), (-6.2, 106.8, "api-as"), (0, -150, None)])
def test_region(lat, lon, expected):
    assert nearby.region(lat, lon) == expected


def test_backup_then_saved_results_then_clear_error(monkeypatch):
    search = nearby.understand("pharmacy within 1 km")
    find = lambda: asyncio.run(nearby.find(search, 10.0, 10.0))
    monkeypatch.setattr(nearby, "fetch_json", fake({}))
    with pytest.raises(common.SourceError):
        find()
    nearby.paused_until.clear()
    monkeypatch.setattr(nearby, "fetch_json", fake({"Dresel api-af": SHOP}))
    assert find()["places"][0]["name"] == "Real Shop"
    monkeypatch.setattr(nearby.places_cache, "seconds", -1)  # everything is now expired
    nearby.paused_until.clear()
    monkeypatch.setattr(nearby, "fetch_json", fake({"Private.coffee": SHOP}))
    assert find()["source"] == "Overpass"  # the second server takes over
    nearby.paused_until.clear()
    monkeypatch.setattr(nearby, "fetch_json", fake({"Photon": {"features": []}}))
    assert find()["source"] == "Photon"
    monkeypatch.setattr(nearby, "fetch_json", fake({}))
    assert find()["source"] == "Overpass" and len(find()["places"]) == 1


def test_api_errors_are_readable(monkeypatch):
    client = TestClient(web.app)
    monkeypatch.setattr(nearby, "fetch_json", fake({"Nominatim": []}))
    for url, status, code in [("/api/nearby?q=pharmacy", 422, "no_location"),
                              ("/api/nearby?q=find+me+something&lat=1&lon=1", 422, "not_understood"),
                              ("/api/geocode?place=zzqq", 404, "place_not_found"),
                              ("/api/nearby?q=bank+in+zzqq", 404, "place_not_found")]:
        reply = client.get(url)
        assert (reply.status_code, reply.json()["error"]) == (status, code)
    monkeypatch.setattr(nearby, "fetch_json", fake({}))
    assert client.get("/api/nearby?q=bank&lat=1&lon=1").status_code == 503


def test_crowded_area_is_searched_again_closer_in(monkeypatch):
    crowd = {"elements": [{"type": "node", "id": i, "lat": 10.01, "lon": 10.0, "tags": {"amenity": "cafe"}} for i in range(500)]}
    close = {"elements": [{"type": "node", "id": 999, "lat": 10.0001, "lon": 10.0, "tags": {"amenity": "cafe", "name": "Next door"}}]}
    async def fetch(url, *, name, data, **kwargs):
        return close if "around:400," in data["data"] else crowd
    monkeypatch.setattr(nearby, "fetch_json", fetch)
    result = asyncio.run(nearby.find(nearby.understand("cafe"), 10.0, 10.0))
    assert result["places"][0]["name"] == "Next door" and result["radius"] == 400
