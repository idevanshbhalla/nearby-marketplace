import { api, calm, el, icon, link } from "./shared.js";

const $ = id => document.getElementById(id);
const CHIPS = [["Pharmacies", "health"], ["Hospitals", "health"], ["Restaurants", "food"], ["Groceries", "bag"], ["ATMs", "money"],
  ["Cafes", "cup"], ["Petrol stations", "fuel"], ["Salons", "scissors"], ["Car repair", "wrench"]];
const EXAMPLES = ["Pharmacies in Adelaide", "Coffee in Connaught Place, Delhi", "I have a toothache in Lucknow"];

// Which icon and colour a kind of place gets on the map and in the list. The first match wins.
const LOOKS = [
  [/pharm|hospital|doctor|clinic|dentist|chemist|optic|veter/, "health", "#c22b45"],
  [/cafe|coffee|tea|bar|pub/, "cup", "#8a4f16"],
  [/restaurant|food|bakery|pastry/, "food", "#b8480b"],
  [/car.repair|tyres|motorcycle|bicycle|plumber|electrician|hardware|doityourself/, "wrench", "#3d5a80"],
  [/fuel|charging|parking/, "fuel", "#3d5a80"],
  [/atm|bank/, "money", "#1f6f3f"],
  [/hair|beauty|tailor|tattoo/, "scissors", "#8c2f86"],
  [/hotel|guest|hostel/, "bed", "#4a45a8"],
  [/school|library|book|station|kinder/, "book", "#4a45a8"],
  [/park|garden|sport|fitness/, "tree", "#1f6f3f"],
  [/supermarket|convenience|grocer|clothes|mall|boutique/, "bag", "#1f6f3f"],
];
const lookOf = kind => LOOKS.find(([words]) => words.test(kind)) || [null, "store", "#0b6b57"];

let here = null;      // {lat, lon, label}: the location every search uses
let running = null;   // the request in progress, cancelled when a newer one starts
const cards = new Map();
const markers = new Map();

$("locate").prepend(icon("target"));
$("placeForm").prepend(icon("place"));
$("searchForm").prepend(icon("search"));
$("here").prepend(icon("search"));

// ---------- map ----------
const map = L.map("map", { zoomControl: false }).setView([24, 60], 3);
L.control.zoom({ position: "bottomright" }).addTo(map);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);
const pins = L.layerGroup().addTo(map);
map.on("dragend", () => { $("here").hidden = false; });

// The blue dot. It sends out rings while a search runs, and one last ring when results arrive.
const sweep = el("div", { className: "sweep" });
const me = L.marker([0, 0], { icon: L.divIcon({ html: el("div", {}, sweep, el("div", { className: "me" })), className: "", iconSize: [0, 0] }), interactive: false, keyboard: false, zIndexOffset: -1000 });
function showMe(state) {
  if (!here) return;
  me.setLatLng([here.lat, here.lon]).addTo(map);
  sweep.className = `sweep ${state}`;
}

// ---------- messages ----------
function say(text, isProblem = false) {
  $("status").replaceChildren(el("p", { className: isProblem ? "note" : "soft" }, text));
}
const metres = m => m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(1)} km`;

// First visit: a small picture and examples that work without setting a location.
function introduce() {
  const picture = el("div");
  picture.innerHTML = `<svg viewBox="0 0 400 170" aria-hidden="true"><rect width="400" height="170" fill="#d9e9df"/>
    <path d="M-10 128C70 96 120 150 200 118S330 70 410 96v80H-10z" fill="#bcdccb"/>
    <path d="M-10 60 160 44l90 20 160-34M96-10l34 60-22 130M286-10l-34 74 50 116" fill="none" stroke="#fff" stroke-width="11"/>
    <path d="M252 64 160 44" fill="none" stroke="#1769e0" stroke-width="5" stroke-dasharray="1 11" stroke-linecap="round"/>
    <circle cx="252" cy="66" r="34" fill="#1769e0" opacity=".14"/><circle cx="252" cy="66" r="10" fill="#1769e0" stroke="#fff" stroke-width="4"/>
    <g transform="translate(143 2)"><path fill="#c22b45" d="M17 42C7 30 0 24 0 16a17 17 0 0 1 34 0c0 8-7 14-17 26z"/><path d="M17 9v14M10 16h14" stroke="#fff" stroke-width="3.5" stroke-linecap="round"/></g>
    <g transform="translate(310 58)"><path fill="#b8480b" d="M17 42C7 30 0 24 0 16a17 17 0 0 1 34 0c0 8-7 14-17 26z"/><circle cx="17" cy="16" r="5" fill="#fff"/></g>
    <g transform="translate(84 82)"><path fill="#0b6b57" d="M17 42C7 30 0 24 0 16a17 17 0 0 1 34 0c0 8-7 14-17 26z"/><circle cx="17" cy="16" r="5" fill="#fff"/></g></svg>`;
  $("status").replaceChildren(el("div", { className: "intro" }, picture.firstChild,
    el("h2", {}, "Set a location and tell us what you need."),
    el("p", { className: "soft" }, "Or name both in one sentence:"),
    el("div", { className: "tries" }, ...EXAMPLES.map(text =>
      el("button", { type: "button", onclick: () => { $("q").value = text; search(); } }, icon("search"), text)))));
}

// ---------- location: three ways in, all end in setLocation ----------
function setLocation(place) {
  here = place;
  $("place").value = place.label;
  $("here").hidden = true;
  clear();
  map.setView([place.lat, place.lon], 14);
  showMe("");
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
  $("locate").classList.add("busy");
  const done = () => $("locate").classList.remove("busy");
  navigator.geolocation.getCurrentPosition(
    ({ coords }) => { done(); setLocation({ lat: coords.latitude, lon: coords.longitude, label: "My location" }); },
    error => {
      done();
      say(error.code === 1 ? "Location access is blocked. Type a place instead, or allow location in your browser settings."
                           : "We could not detect your location. Type a place instead.", true);
    },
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
  clear();
  say(message);
  $("list").replaceChildren(...[70, 52, 64, 46].map(width =>
    el("div", { className: "ghost", ariaHidden: "true" }, el("i"), el("div", {}, el("i"), el("i", { style: `--w:${width}%` })))));
  return running.signal;
}
function fail(error) {
  if (error.name === "AbortError") return;  // a newer request replaced this one
  clear();
  showMe("");
  say(error.message, true);
}
function clear() { $("list").replaceChildren(); pins.clearLayers(); cards.clear(); markers.clear(); }

async function search() {
  const q = $("q").value.trim();
  markChips();
  if (q.length < 2) return here ? say("Now tell us what you need.") : introduce();
  const signal = begin("Searching live map data. This can take a few seconds…");
  showMe("searching");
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
$("chips").append(...CHIPS.map(([name, picture]) =>
  el("button", { type: "button", onclick: () => { $("q").value = name; search(); } }, icon(picture), name)));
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
    status.push(el("p", { className: "count" }, `${search.label}: ${count} found within ${metres(radius)}`));
  } else {
    status.push(el("p", { className: "note" }, `Nothing found for ${search.label} within ${metres(radius)}. The map data may be missing some businesses here. Try another word or place.`));
  }
  if (search.words && search.tags.length && !places.some(p => p.name_match) && places.length)
    status.push(el("p", { className: "note" }, `No name matched “${search.words}”, so these are all nearby ${search.label.toLowerCase()}.`));
  for (const note of search.notes) status.push(el("p", { className: "note" }, note));
  if (source === "Photon") status.push(el("p", { className: "note" }, "The main map service is busy, so this comes from a backup with fewer details and possibly fewer results."));
  if (age) status.push(el("p", { className: "note" }, `Live services are down. These results were saved ${Math.max(1, Math.round(age / 60))} min ago.`));
  $("status").replaceChildren(...status);

  // Fit the map to the nearest results, so one far-away place does not zoom it out.
  const nearest = places.slice(0, 25).map(p => [p.lat, p.lon]);
  map.fitBounds([[center.lat, center.lon], ...nearest], { padding: [50, 50], maxZoom: 16, animate: false });
  $("here").hidden = true;
  showMe("found");
  L.circle([center.lat, center.lon], { radius, color: "#1769e0", weight: 1.5, dashArray: "2 7", fill: false, interactive: false }).addTo(pins);

  // Pins land as the ring reaches them, so the nearest come first.
  const farthest = Math.max(1, ...places.map(p => p.distance));
  places.forEach((place, i) => {
    const [, picture, colour] = lookOf(place.kind);
    const shape = el("div", { className: "pin", style: `--c:${colour};--wait:${Math.round(650 * place.distance / farthest)}ms` }, pinShape(picture));
    const pin = L.marker([place.lat, place.lon], { icon: L.divIcon({ html: shape, className: "", iconSize: [34, 42], iconAnchor: [17, 42], tooltipAnchor: [0, -42] }), alt: place.name, keyboard: false })
      .bindTooltip(el("span", {}, `${place.name}, ${metres(place.distance)}`), { direction: "top" }).addTo(pins);
    const card = placeCard(place, picture, colour, i);
    pin.on("click", () => { select(place.id); card.scrollIntoView({ behavior: calm() ? "auto" : "smooth", block: "center" }); });
    card.onclick = event => {
      if (event.target.closest("a")) return;
      select(place.id);
      map.panTo([place.lat, place.lon], { animate: !calm() });
      pin.openTooltip();
    };
    card.onmouseenter = () => pin.getElement()?.classList.add("on");
    card.onmouseleave = () => { if (!card.classList.contains("on")) pin.getElement()?.classList.remove("on"); };
    cards.set(place.id, card);
    markers.set(place.id, pin);
    $("list").append(card);
  });
  document.querySelector(".results").scrollTop = 0;
}

function pinShape(picture) {
  const holder = el("div", { className: "grow" });
  holder.innerHTML = '<svg class="body" viewBox="0 0 34 42" aria-hidden="true"><path fill="currentColor" stroke="#fff" stroke-width="2" d="M17 41C8 30 1 24 1 16a16 16 0 0 1 32 0c0 8-7 14-16 25z"/></svg>';
  holder.append(icon(picture));
  return holder;
}

function select(id) {
  for (const [key, card] of cards) {
    card.classList.toggle("on", key === id);
    markers.get(key).getElement()?.classList.toggle("on", key === id);
  }
}

function placeCard(p, picture, colour, i) {
  const phone = p.phone?.split(";")[0].trim();
  return el("article", { className: "place", style: `--c:${colour};--wait:${Math.min(i, 8) * 45}ms` },
    el("div", { className: "mark" }, icon(picture)),
    el("h2", {}, p.name), el("span", { className: "dist" }, metres(p.distance)),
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
