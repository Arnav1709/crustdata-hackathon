"""City name → coordinates via Open-Meteo geocoding (free, no key)."""

import logging

import httpx

from app import llm

log = logging.getLogger(__name__)

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"


def geocode(city: str, *, timeout: float = 3.0) -> dict | None:
    """{"city", "lat", "lng"} for the best Indian match, or None."""
    params = {"name": city, "count": 1, "language": "en", "countryCode": "IN", "format": "json"}
    try:
        resp = llm.client().get(GEOCODE_URL, params=params, timeout=timeout)
    except httpx.HTTPError as exc:
        log.warning("geocoding failed: %s", type(exc).__name__)
        return None
    if resp.status_code >= 400:
        log.warning("geocoding failed: HTTP %s", resp.status_code)
        return None
    try:
        top = resp.json()["results"][0]
        lat, lng = float(top["latitude"]), float(top["longitude"])
        name = str(top["name"])[:80]
    except (ValueError, KeyError, IndexError, TypeError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    return {"city": name, "lat": lat, "lng": lng}
