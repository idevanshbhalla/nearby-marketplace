"""Find real businesses near a place.

  sentence -> understand() -> what, where, how far
  place    -> geocode()    -> coordinates   (Nominatim, then Photon)
  both     -> find()       -> businesses    (Overpass servers, then Photon, then old cache)

All of them serve OpenStreetMap data, need no key, and allow use in small apps.
"""
import asyncio
import math
import re
import time

from common import Cache, SourceError, fetch_json

# label, OpenStreetMap tags, words people use (needs as well as names)
CATEGORIES = [
    ("Pharmacies", ["amenity=pharmacy", "shop=chemist"], "pharmacy|pharmacies|chemist|medical store|medical shop|drugstore|medicine|medicines"),
    ("Hospitals", ["amenity=hospital"], "hospital|emergency room"),
    ("Doctors and clinics", ["amenity=doctors", "amenity=clinic"], "doctor|clinic|physician|fever|feeling sick|feel sick"),
    ("Dentists", ["amenity=dentist", "healthcare=dentist"], "dentist|dental|toothache|tooth pain|tooth|teeth"),
    ("Opticians", ["shop=optician"], "optician|glasses|spectacles|eyewear"),
    ("Vets", ["amenity=veterinary"], "vet|veterinary|sick dog|sick cat|animal hospital"),
    ("Restaurants", ["amenity=restaurant", "amenity=fast_food", "amenity=food_court"], "restaurant|food|eat|lunch|dinner|hungry|biryani|pizza|dhaba"),
    ("Cafes", ["amenity=cafe", "shop=coffee"], "cafe|café|coffee|coffee shop|chai|tea"),
    ("Bars and pubs", ["amenity=bar", "amenity=pub"], "bar|pub|beer"),
    ("Bakeries", ["shop=bakery", "shop=pastry"], "bakery|bakeries|cake|bread|pastry"),
    ("Groceries", ["shop=supermarket", "shop=convenience", "shop=greengrocer", "shop=grocery"], "grocery|groceries|supermarket|kirana|vegetables|milk|convenience store|general store"),
    ("ATMs", ["amenity=atm"], "atm|cash machine|withdraw cash|cash"),
    ("Banks", ["amenity=bank"], "bank"),
    ("Petrol stations", ["amenity=fuel"], "petrol|petrol pump|petrol station|fuel|gas station|diesel"),
    ("EV charging", ["amenity=charging_station"], "ev charging|ev charger|charging station|charge my car"),
    ("Car repair", ["shop=car_repair", "shop=tyres"], "car repair|mechanic|garage|puncture|flat tyre|flat tire|car broke down|fix my car|car service"),
    ("Bike repair", ["shop=motorcycle_repair", "shop=bicycle"], "bike repair|fix my bike|motorcycle repair|bicycle|cycle shop"),
    ("Parking", ["amenity=parking"], "parking|park my car"),
    ("Salons", ["shop=hairdresser", "shop=beauty"], "salon|haircut|hairdresser|barber|parlour|beauty parlour|spa"),
    ("Gyms", ["leisure=fitness_centre", "leisure=sports_centre"], "gym|fitness|workout|yoga"),
    ("Hotels", ["tourism=hotel", "tourism=guest_house", "tourism=hostel"], "hotel|hostel|guest house|place to stay|somewhere to stay|lodge"),
    ("Schools", ["amenity=school", "amenity=kindergarten"], "school|kindergarten|playschool"),
    ("Libraries", ["amenity=library"], "library|libraries"),
    ("Bookshops", ["shop=books", "shop=stationery"], "bookshop|bookstore|book shop|book store|books|stationery|stationary"),
    ("Mobile phone shops", ["shop=mobile_phone"], "mobile shop|mobile repair|phone repair|phone shop|phone screen|broken phone|fix my phone"),
    ("Electronics", ["shop=electronics", "shop=computer"], "electronics|laptop|laptop repair|computer shop|computer repair"),
    ("Clothes shops", ["shop=clothes", "shop=boutique"], "clothes|clothing|clothes shop|boutique"),
    ("Tailors", ["shop=tailor", "craft=tailor"], "tailor|alteration|alterations"),
    ("Laundry", ["shop=laundry", "shop=dry_cleaning"], "laundry|dry cleaner|dry cleaning|laundromat"),
    ("Hardware shops", ["shop=hardware", "shop=doityourself"], "hardware|hardware store|paint shop|tools"),
    ("Plumbers", ["craft=plumber"], "plumber|leaking tap|leaking pipe|pipe leak"),
    ("Electricians", ["craft=electrician"], "electrician|wiring"),
    ("Architects", ["office=architect"], "architect|architecture firm"),
    ("Post offices", ["amenity=post_office", "office=courier"], "post office|courier|send a parcel"),
    ("Police", ["amenity=police"], "police"),
    ("Cinemas", ["amenity=cinema"], "cinema|movie|movie theatre|movies"),
    ("Parks", ["leisure=park"], "park|garden"),
]
# Longest phrase first, so "car repair" wins over "car" and "coffee shop" over "coffee".
PHRASES = sorted(((phrase, i) for i, c in enumerate(CATEGORIES) for phrase in c[2].split("|")),
                 key=lambda pair: -len(pair[0]))

BUSINESS_KEYS = ["amenity", "shop", "office", "craft", "healthcare", "leisure", "tourism"]
FILLER = set("""a an the i i'm im am me my is are was there any some find show get need want looking look for to of
    and or with near nearby nearest closest close around here in at on where can could would please you give buy
    have has got that this place places shop shops store stores service services business businesses good somewhere
    something someone book pain evening morning tonight today who which what's what do does fix repair broken now open""".split())
CANNOT_JUDGE = {"best": "ratings", "top": "ratings", "rated": "ratings", "cheap": "prices", "cheapest": "prices",
                "affordable": "prices", "budget": "prices"}
NOT_A_PLACE = re.compile(r"^(me|here|my|the|a|an|this|pain|need|case|person)\b")


def understand(text):
    """Turn a plain sentence into a search. Rules only, so it is instant, free and predictable."""
    text = " ".join(text.lower().replace("’", "'").split())
    result = {"label": "", "tags": [], "words": "", "place": "", "radius": None, "notes": []}

    distance = re.search(r"\b(?:within|under|in)?\s*(\d+(?:\.\d+)?)\s*(km|kms|kilomet(?:er|re)s?|m|met(?:er|re)s?)\b", text)
    if distance:
        metres = float(distance[1]) * (1000 if distance[2].startswith("k") else 1)
        result["radius"] = int(min(max(metres, 200), 15000))
        text = " ".join((text[:distance.start()] + " " + text[distance.end():]).split())

    if re.search(r"\bopen (now|late|today)\b|\b24 ?(hours?|hrs?|x ?7|/7)\b", text):
        result["notes"].append("Opening hours are shown where OpenStreetMap has them, but results are not filtered by them.")
        text = re.sub(r"\bopen (now|late|today)\b|\b24 ?(hours?|hrs?|x ?7|/7)\b", " ", text)

    text = re.sub(r"\b(near|around|close to) (me|here)\b|\bnearby\b", " ", text)

    # "dentist in Adelaide" also changes the location. "pain in my tooth" must not.
    where = re.search(r"\b(?:near|in|around|close to)\s+([^?!.]+)", text)
    if where and not NOT_A_PLACE.match(where[1].strip()):
        result["place"] = where[1].strip(" ,")
        text = text[:where.start()]

    for phrase, index in PHRASES:
        match = re.search(rf"\b{re.escape(phrase)}(?:s|es)?\b", text)
        if match:
            result["label"], result["tags"] = CATEGORIES[index][0], CATEGORIES[index][1]
            text = text[:match.start()] + " " + text[match.end():]
            break

    left = []
    for word in re.findall(r"[^\s,.?!;:\"()]+", text):
        if word in CANNOT_JUDGE:
            note = f"OpenStreetMap has no {CANNOT_JUDGE[word]}, so “{word}” was ignored. Results are sorted by distance."
            if note not in result["notes"]:
                result["notes"].append(note)
        elif word not in FILLER:
            left.append(word)
    result["words"] = " ".join(left)
    if not result["label"]:
        result["label"] = f"“{result['words']}”" if result["words"] else ""
    return result


def distance_m(lat1, lon1, lat2, lon2):
    """Straight-line distance in metres (haversine formula)."""
    a1, a2 = math.radians(lat1), math.radians(lat2)
    h = (math.sin((a2 - a1) / 2) ** 2
         + math.cos(a1) * math.cos(a2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return round(2 * 6371000 * math.asin(math.sqrt(h)))


# ---------- place name -> coordinates ----------

geocode_cache = Cache(seconds=24 * 3600)
nominatim_lock = asyncio.Lock()
nominatim_last = 0.0


async def geocode(place):
    key = place.lower().strip()
    if saved := geocode_cache.get(key):
        return saved
    try:
        found = await _nominatim(place)
    except SourceError:
        found = await _photon_geocode(place)
    if found:
        geocode_cache.set(key, found)
    return found


async def _nominatim(place):
    """Nominatim allows one request a second, so calls queue behind a lock."""
    global nominatim_last
    async with nominatim_lock:
        await asyncio.sleep(max(0, nominatim_last + 1.1 - time.monotonic()))
        nominatim_last = time.monotonic()
        rows = await fetch_json("https://nominatim.openstreetmap.org/search", name="Nominatim", timeout=6,
                                params={"q": place, "format": "jsonv2", "limit": 1, "accept-language": "en"})
    if not rows:
        return None
    return {"lat": float(rows[0]["lat"]), "lon": float(rows[0]["lon"]), "label": rows[0]["display_name"]}


async def _photon_geocode(place):
    data = await fetch_json("https://photon.komoot.io/api/", name="Place search", timeout=8,
                            params={"q": place, "limit": 1, "lang": "en"})
    if not data["features"]:
        return None
    feature = data["features"][0]
    lon, lat = feature["geometry"]["coordinates"]
    p = feature["properties"]
    label = ", ".join(dict.fromkeys(p[k] for k in ("name", "city", "state", "country") if p.get(k)))
    return {"lat": lat, "lon": lon, "label": label}


# ---------- coordinates + tags -> businesses ----------

places_cache = Cache(seconds=15 * 60)
paused_until = {}  # server name -> time. After a failure a server is skipped for a minute.

# Overpass servers whose published terms allow use in apps. The best-known one, overpass-api.de,
# is left out on purpose: its policy reserves it for the OpenStreetMap community.
DRESEL = "https://ovp.dresel.systems/{}/interpreter"         # free for apps, one database per continent
COFFEE = "https://overpass.private.coffee/api/interpreter"   # free for any project, whole world, often busy

# Rough boxes: south, west, north, east, database. The first match wins. A wrong guess near a
# border gives an empty answer, which find() double-checks with Photon.
LIMIT = 500  # most places to ask for at once
REGIONS = [
    (24, -170, 84, -30, "api-na"), (14.5, -120, 24, -87, "api-na"),
    (-56, -82, 7.5, -30, "api-sa"), (7.5, -77.3, 12.7, -59.5, "api-sa"), (7, -93, 24, -59, "api-ca"),
    (36, -30, 72, 44, "api"), (-36, -26, 36, 34.5, "api-af"), (-36, 34.5, 12, 58, "api-af"),
    (-50, 110, -11, 180, "api-oc"), (-50, 141, 0, 180, "api-oc"), (-11, 34.5, 56, 150, "api-as"),
]


def region(lat, lon):
    return next((r[4] for r in REGIONS if r[0] <= lat <= r[2] and r[1] <= lon <= r[3]), None)


async def find(search, lat, lon):
    """Return places sorted by distance, which source answered, and how old the data is."""
    # Start close and widen only if there is little nearby. A distance the user typed is respected.
    steps = [1500, 5000, 15000] if search["tags"] else [5000, 15000]
    if search["radius"]:
        steps = [search["radius"]]
    for radius in steps:
        result = await _find_within(search, lat, lon, radius)
        if len(result["places"]) >= 5:
            break
    if len(result["places"]) >= LIMIT and radius > 400:
        # The server stops at LIMIT in no particular order, so the nearest may be missing. Look closer in.
        closer = await _find_within(search, lat, lon, 400)
        if closer["places"]:
            result, radius = closer, 400
    if not result["places"] and result["source"] == "Overpass" and search["tags"]:
        try:  # "nothing here" is a strong claim, so ask a second source before making it
            second = await _photon(search, lat, lon, radius)
            if second:
                result = {"places": second, "source": "Photon", "age": 0}
        except SourceError:
            pass
    # "apollo pharmacy": names containing "apollo" come first, the rest follow by distance.
    words = search["words"].split() if search["tags"] else []
    places = [{**p, "name_match": bool(words) and all(w in p["name"].lower() for w in words)} for p in result["places"]]
    places.sort(key=lambda p: (not p["name_match"], p["distance"]))
    return {**result, "places": places[:60], "total": len(places), "radius": radius}


async def _find_within(search, lat, lon, radius):
    key = (tuple(search["tags"]) or search["words"], lat, lon, radius)
    if saved := places_cache.get(key):
        return saved
    try:
        if search["tags"]:
            result = await _by_category(search, lat, lon, radius)
        else:
            result = await _by_words(search, lat, lon, radius)
    except SourceError:
        if stale := places_cache.get_stale(key):
            return {**stale[0], "age": stale[1]}
        raise SourceError("The map data services are unavailable right now. Please try again in a minute.") from None
    if result["source"] == "Overpass":  # backup answers are not kept, so the fuller source is retried soon
        places_cache.set(key, result)
    return result


async def _by_category(search, lat, lon, radius):
    try:
        return {"places": await _overpass(search["tags"], lat, lon, radius), "source": "Overpass", "age": 0}
    except SourceError:
        return {"places": await _photon(search, lat, lon, radius), "source": "Photon", "age": 0}


async def _by_words(search, lat, lon, radius):
    """No known category. Photon searches names; Overpass checks if the words are a tag ("tattoo" -> shop=tattoo)."""
    value = re.sub(r"[\W_]+", "_", search["words"]).strip("_")  # letters and digits only, so it cannot alter the query
    names, tagged = await asyncio.gather(
        _photon(search, lat, lon, radius),
        _overpass([f"{key}={value}" for key in BUSINESS_KEYS], lat, lon, radius) if value.isascii() and value else _nothing(),
        return_exceptions=True)
    answers = [a for a in (tagged, names) if not isinstance(a, BaseException)]
    if not answers:
        raise names
    unique = {place["id"]: place for answer in reversed(answers) for place in answer}  # Overpass details win
    return {"places": list(unique.values()), "source": "Overpass" if len(answers) == 2 else "Photon", "age": 0}


async def _nothing():
    return []


async def _overpass(tags, lat, lon, radius):
    """Ask each permitted server in turn until one answers."""
    area = f"(around:{radius},{lat},{lon})"
    lines = "".join('nwr["{}"="{}"]{};'.format(*tag.split("="), area) for tag in tags)
    query = f"[out:json][timeout:8];({lines});out center {LIMIT};"
    servers = [("Private.coffee", COFFEE)]
    if name := region(lat, lon):
        servers.insert(0, (f"Dresel {name}", DRESEL.format(name)))

    for name, url in servers:
        if time.monotonic() < paused_until.get(name, 0):
            continue
        try:
            data = await fetch_json(url, name=name, data={"data": query}, timeout=9)
            if "error" in data.get("remark", ""):  # Overpass reports its own timeouts inside a 200 reply
                raise SourceError(f"{name} ran out of time")
            return _read_overpass(data["elements"], lat, lon)
        except SourceError:
            paused_until[name] = time.monotonic() + 60
    raise SourceError("Overpass is busy")


def _read_overpass(elements, lat, lon):
    places = []
    for item in elements:
        tags, point = item.get("tags", {}), item.get("center", item)
        kind = next((tags[k] for k in BUSINESS_KEYS if k in tags), None)
        if not kind or "lat" not in point:
            continue
        street = " ".join(filter(None, [tags.get("addr:housenumber"), tags.get("addr:street")]))
        places.append(_place(
            lat, lon, point["lat"], point["lon"], f"{item['type']}/{item['id']}", kind,
            name=tags.get("name:en") or tags.get("name") or tags.get("brand"),
            address=", ".join(filter(None, [street, tags.get("addr:suburb"), tags.get("addr:city")])),
            phone=tags.get("phone") or tags.get("contact:phone"),
            website=tags.get("website") or tags.get("contact:website"),
            hours=tags.get("opening_hours")))
    return places


async def _photon(search, lat, lon, radius):
    params = {"lat": lat, "lon": lon, "limit": 50, "lang": "en"}
    if search["tags"]:
        url = "https://photon.komoot.io/reverse"
        params |= {"radius": radius / 1000, "osm_tag": [t.replace("=", ":") for t in search["tags"]]}
    else:
        url = "https://photon.komoot.io/api/"
        dlat = radius / 111000  # metres to degrees
        dlon = dlat / max(math.cos(math.radians(lat)), 0.01)
        params |= {"q": search["words"], "osm_tag": BUSINESS_KEYS,
                   "bbox": f"{lon - dlon},{lat - dlat},{lon + dlon},{lat + dlat}"}
    data = await fetch_json(url, name="Photon", params=params, timeout=8)
    places = []
    for feature in data["features"]:
        p = feature["properties"]
        plon, plat = feature["geometry"]["coordinates"]
        street = " ".join(filter(None, [p.get("housenumber"), p.get("street")]))
        kind = {"N": "node", "W": "way", "R": "relation"}[p["osm_type"]]
        place = _place(lat, lon, plat, plon, f"{kind}/{p['osm_id']}", p["osm_value"], name=p.get("name"),
                       address=", ".join(filter(None, [street, p.get("district"), p.get("city")])))
        if place["distance"] <= radius:
            places.append(place)
    return places


def _place(from_lat, from_lon, lat, lon, osm, kind, name=None, address="", phone=None, website=None, hours=None):
    kind = kind.replace("_", " ")
    return {"id": osm, "name": name or f"Unnamed {kind}", "kind": kind, "lat": lat, "lon": lon,
            "distance": distance_m(from_lat, from_lon, lat, lon), "address": address, "phone": phone,
            "website": website, "hours": hours, "source_url": f"https://www.openstreetmap.org/{osm}",
            "directions_url": f"https://www.google.com/maps/dir/?api=1&destination={lat},{lon}"}
