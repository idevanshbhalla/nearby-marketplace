"""Web server: one page and two JSON endpoints."""
from pathlib import Path

from fastapi import FastAPI, Query, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import nearby
from common import SourceError

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Nearby")


def problem(status, code, message):
    return JSONResponse({"error": code, "message": message}, status, headers={"Cache-Control": "no-store"})


@app.exception_handler(SourceError)
async def source_failed(request, error):
    return problem(503, "source_down", str(error))


@app.get("/api/geocode")
async def api_geocode(response: Response, place: str = Query(min_length=2, max_length=120)):
    found = await nearby.geocode(place)
    if not found:
        return problem(404, "place_not_found", f"We could not find “{place}”. Try adding a city or country.")
    response.headers["Cache-Control"] = "public, s-maxage=86400"
    return found


@app.get("/api/nearby")
async def api_nearby(response: Response, q: str = Query(min_length=2, max_length=200),
                     lat: float | None = Query(None, ge=-90, le=90), lon: float | None = Query(None, ge=-180, le=180)):
    search = nearby.understand(q)
    if not search["tags"] and not search["words"]:
        return problem(422, "not_understood", "Tell us what you are looking for, such as “pharmacy” or “somewhere to eat”.")

    # A place named in the sentence ("dentist in Adelaide") wins over the current location.
    moved_to = None
    if search["place"]:
        moved_to = await nearby.geocode(search["place"])
        if moved_to:
            lat, lon = moved_to["lat"], moved_to["lon"]
        else:
            return problem(404, "place_not_found", f"We could not find “{search['place']}”. Try adding a city or country.")
    if lat is None or lon is None:
        return problem(422, "no_location", "Choose a location first, or name one, such as “pharmacies in Adelaide”.")

    lat, lon = round(lat, 4), round(lon, 4)  # about 11 metres: helps caching and shares less precise data
    result = await nearby.find(search, lat, lon)
    fresh = result["source"] == "Overpass" and not result["age"]
    response.headers["Cache-Control"] = "public, s-maxage=600" if fresh else "no-store"
    return {"search": search, "center": {"lat": lat, "lon": lon}, "moved_to": moved_to, **result}


@app.get("/")
async def home():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
