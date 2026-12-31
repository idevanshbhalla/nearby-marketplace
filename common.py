"""Shared plumbing: one HTTP helper and one small cache, used for every outside request."""
import time

import httpx

# Public services ask clients to identify themselves.
HEADERS = {"User-Agent": "nearby-prototype/1.0"}


class SourceError(Exception):
    """An outside service failed. The message is safe to show to a user."""


async def fetch_json(url, *, name, params=None, data=None, timeout=10):
    """GET (or POST, if data is given) and return JSON, or raise SourceError."""
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=timeout, follow_redirects=True) as client:
            if data is None:
                response = await client.get(url, params=params)
            else:
                response = await client.post(url, data=data)
    except httpx.TimeoutException:
        raise SourceError(f"{name} took too long to answer") from None
    except httpx.HTTPError:
        raise SourceError(f"{name} could not be reached") from None

    if response.status_code == 429:
        raise SourceError(f"{name} is limiting requests right now")
    if response.status_code in (401, 403):
        raise SourceError(f"{name} refused the request (access or daily quota)")
    if response.status_code >= 400:
        raise SourceError(f"{name} returned an error ({response.status_code})")
    try:
        return response.json()
    except ValueError:
        raise SourceError(f"{name} sent a reply we could not read") from None


class Cache:
    """In-memory cache. Expired entries are kept so they can be served, clearly
    labelled as old, when the live source is down."""

    def __init__(self, seconds, max_items=500):
        self.seconds = seconds
        self.max_items = max_items
        self.items = {}

    def get(self, key):
        saved = self.items.get(key)
        if saved and time.time() - saved[0] < self.seconds:
            return saved[1]
        return None

    def get_stale(self, key):
        """Return (value, age in seconds) whatever its age, or None."""
        saved = self.items.get(key)
        return (saved[1], int(time.time() - saved[0])) if saved else None

    def set(self, key, value):
        if key not in self.items and len(self.items) >= self.max_items:
            self.items.pop(next(iter(self.items)))  # drop the oldest entry
        self.items[key] = (time.time(), value)
