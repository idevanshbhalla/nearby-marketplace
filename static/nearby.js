import { api, el, link } from "./shared.js";

const $ = id => document.getElementById(id);
const CHIPS = ["Pharmacies", "Hospitals", "Restaurants", "Groceries", "ATMs", "Cafes", "Petrol stations", "Salons", "Car repair"];

let here = null;      // {lat, lon, label}: the location every search uses
let running = null;   // the request in progress, cancelled when a newer one starts
const cards = new Map();

// ---------- map ----------
const map = L.map("map").setView([20, 30], 2);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);
const pins = L.layerGroup().addTo(map);
map.on("dragend", () => { $("here").hidden = false; });

// ---------- messages ----------
function say(text, isProblem = false) {
  $("status").replaceChildren(el("p", { className: isProblem ? "note" : "soft" }, text));
}
const metres = m => m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(1)} km`;

// ---------- location: three ways in, all end in setLocation ----------
function setLocation(place) {
  here = place;
  $("place").value = place.label;
  $("here").hidden = true;
  map.setView([place.lat, place.lon], 14);
  search();
}

$("placeForm").onsubmit = async event => {
  event.preventDefault();
  const place = $("place").value.trim();
  if (place.length < 2) return say("Type a city, area or address first.", true);
  const signal = begin("Finding that place…");
  try { setLocation(await api("/api/geocode", { place }, signal)); }
  catch (error) { fail(error); }
};

$("locate").onclick = () => {
  if (!navigator.geolocation) return say("This browser cannot share a location. Type a place instead.", true);
  say("Asking your browser for your location…");
  navigator.geolocation.getCurrentPosition(
    ({ coords }) => setLocation({ lat: coords.latitude, lon: coords.longitude, label: "My location" }),
    error => say(error.code === 1 ? "Location access is blocked. Type a place instead, or allow location in your browser settings."
                                  : "We could not detect your location. Type a place instead.", true),
    { timeout: 10000, maximumAge: 60000 });
};

$("here").onclick = () => {
  const { lat, lng } = map.getCenter().wrap();
  setLocation({ lat, lon: lng, label: "Map area" });
};

// ---------- search ----------
function begin(message) {
  running?.abort();
  running = new AbortController();
  say(message);
  return running.signal;
}
function fail(error) {
  if (error.name === "AbortError") return;  // a newer request replaced this one
  clear();
  say(error.message, true);
}
function clear() { $("list").replaceChildren(); pins.clearLayers(); cards.clear(); }

async function search() {
  const q = $("q").value.trim();
  markChips();
  if (q.length < 2) return say(here ? "Now tell us what you need." : "Set a location and tell us what you need.");
  const signal = begin("Searching live map data. This can take a few seconds…");
  try {
    const data = await api("/api/nearby", here ? { q, lat: here.lat, lon: here.lon } : { q }, signal);
    if (data.moved_to) {               // the sentence named a place, so that is now the location
      here = data.moved_to;
      $("place").value = here.label;
    }
    show(data);
    remember(q);
  } catch (error) { fail(error); }
}

$("searchForm").onsubmit = event => { event.preventDefault(); search(); };
$("chips").append(...CHIPS.map(name => el("button", { type: "button", onclick: () => { $("q").value = name; search(); } }, name)));
function markChips() {
  for (const chip of $("chips").children) chip.setAttribute("aria-pressed", chip.textContent.toLowerCase() === $("q").value.trim().toLowerCase());
}

// Keep the search in the address bar so it can be shared. Exact coordinates are left out on purpose.
function remember(q) {
  const params = new URLSearchParams({ q });
  if (!["My location", "Map area"].includes(here.label)) params.set("place", here.label);
  history.replaceState(null, "", `?${params}`);
}

// ---------- results ----------
function show({ search, places, total, radius, source, age, center }) {
  clear();
  const status = [];
  if (places.length) {
    const count = total > places.length ? `Closest ${places.length} of ${total}` : `${total}`;
    status.push(el("p", {}, el("b", {}, `${search.label}: ${count} found within ${metres(radius)}`)));
  } else {
    status.push(el("p", { className: "note" }, `Nothing found for ${search.label} within ${metres(radius)}. The map data may be missing some businesses here. Try another word or place.`));
  }
  if (search.words && search.tags.length && !places.some(p => p.name_match) && places.length)
    status.push(el("p", { className: "note" }, `No name matched “${search.words}”, so these are all nearby ${search.label.toLowerCase()}.`));
  for (const note of search.notes) status.push(el("p", { className: "note" }, note));
  if (source === "Photon") status.push(el("p", { className: "note" }, "The main map service is busy, so this comes from a backup with fewer details and possibly fewer results."));
  if (age) status.push(el("p", { className: "note" }, `Live services are down. These results were saved ${Math.max(1, Math.round(age / 60))} min ago.`));
  $("status").replaceChildren(...status);

  L.circleMarker([center.lat, center.lon], { radius: 9, color: "#fff", weight: 3, fillColor: "#1769e0", fillOpacity: 1 })
    .bindTooltip("Search location").addTo(pins);
  for (const place of places) {
    const pin = L.circleMarker([place.lat, place.lon], { radius: 8, color: "#fff", weight: 2, fillColor: "#0b6b57", fillOpacity: 1 })
      .bindTooltip(el("span", {}, `${place.name}, ${metres(place.distance)}`)).addTo(pins);
    const card = placeCard(place);
    pin.on("click", () => { select(place.id); card.scrollIntoView({ behavior: "smooth", block: "center" }); });
    card.onclick = event => { if (event.target.tagName !== "A") { select(place.id); map.panTo([place.lat, place.lon]); pin.openTooltip(); } };
    cards.set(place.id, card);
    $("list").append(card);
  }
  // Fit the map to the nearest results, so one far-away place does not zoom it out.
  const nearest = places.slice(0, 25).map(p => [p.lat, p.lon]);
  map.fitBounds([[center.lat, center.lon], ...nearest], { padding: [40, 40], maxZoom: 16 });
  $("here").hidden = true;
}

function select(id) {
  for (const [key, card] of cards) card.classList.toggle("on", key === id);
}

function placeCard(p) {
  const phone = p.phone?.split(";")[0].trim();
  return el("article", { className: "card place" },
    el("div", { className: "row" }, el("h2", {}, p.name), el("span", { className: "dist" }, metres(p.distance))),
    el("p", { className: "soft" }, [p.kind, p.address].filter(Boolean).join(" · ")),
    p.hours ? el("p", { className: "soft" }, `Hours: ${p.hours}`) : null,
    el("div", { className: "links" },
      link("Directions", p.directions_url),
      phone ? el("a", { href: `tel:${phone.replace(/[^\d+]/g, "")}` }, phone) : null,
      link("Website", p.website),
      link("Source", p.source_url)));
}

// ---------- start: read a shared link ----------
const start = new URLSearchParams(location.search);
$("q").value = start.get("q") || "";
$("place").value = start.get("place") || "";
if ($("place").value) $("placeForm").requestSubmit();
else search();
