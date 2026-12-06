"""The IANA zone at a place, for the local times Revix shows."""

from functools import cache

from timezonefinder import TimezoneFinder


@cache
def finder() -> TimezoneFinder:
    return TimezoneFinder()


def zone_for(lat: float | None, lon: float | None, default: str) -> str:
    """The zone at (lat, lon); open sea gives an `Etc/GMT±N` zone. Falls back to
    `default` when a coordinate is missing or out of range."""
    if lat is None or lon is None:
        return default
    try:
        zone: str | None = finder().timezone_at(lat=lat, lng=lon)
    except ValueError:
        return default
    return zone or default
