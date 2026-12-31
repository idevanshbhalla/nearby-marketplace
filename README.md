# Nearby

Say what you need in plain words and see real businesses around a place, on live public data.

## Run it

Needs Python 3.10 or newer. No API keys are required.

```
pip install -r requirements.txt uvicorn
uvicorn app:app --port 8000
```

Open http://localhost:8000.

**Tests** (offline, including forced outages): `pip install pytest`, then `python -m pytest`

## Try these

- `pharmacies near me`, after setting a location
- `dentist in Adelaide within 2 km`
- `I have a toothache`

## How it is organised

| File | What it does |
|---|---|
| `app.py` | The page and two JSON endpoints |
| `nearby.py` | Understands the sentence, finds the place, finds businesses |
| `common.py` | One HTTP helper and one small cache |
| `static/` | Plain HTML, CSS and JavaScript, no build step |

## Data sources

| Source | Used for | Limits respected |
|---|---|---|
| Nominatim | Place name to coordinates | One request a second per running server, no search-as-you-type, cached for a day |
| Overpass (dresel.systems, private.coffee) | Businesses by category | Servers whose terms allow app use, cached 15 minutes, paused after a failure |
| Photon | Name search, and backup for both of the above | Light use |

Map data © OpenStreetMap contributors, available under the [ODbL](https://www.openstreetmap.org/copyright).

Font: [Onest](https://fonts.google.com/specimen/Onest), SIL Open Font License 1.1.
