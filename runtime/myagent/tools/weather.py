"""Live, source-backed weather with a user-configured default location.

AURA reads `default_location` from AURA_HOME/preferences.json. The environment
variable AURA_DEFAULT_LOCATION takes precedence for managed deployments. Missing
location input therefore uses the user's configured place, not the service's
IP-based guess. Missing or malformed observation fields fail loudly; we never
turn absent weather data into plausible-looking zeroes.
"""
from __future__ import annotations

import json
import math
import os
import pathlib
from urllib.parse import quote
from urllib import request as urlrequest

from ..errors import AuraError, Code, ToolFailed

_ENDPOINT = "https://wttr.in/{loc}?format=j1&lang=bn"
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) aura-v7-weather/1.1"
_DEFAULT_LOCATION = "Khulna, Bangladesh"
_MAX_RESPONSE_BYTES = 1_000_000


def _fetch(url: str) -> bytes:
    req = urlrequest.Request(url, headers={"User-Agent": _UA})
    try:
        with urlrequest.urlopen(req, timeout=12.0) as resp:  # noqa: S310 — HTTPS endpoint built here
            if getattr(resp, "status", 200) >= 400:
                raise ToolFailed(f"weather endpoint returned HTTP {resp.status}")
            raw = resp.read(_MAX_RESPONSE_BYTES + 1)
            if len(raw) > _MAX_RESPONSE_BYTES:
                raise ToolFailed("weather response exceeded the 1 MB size limit")
            return raw
    except ToolFailed:
        raise
    except Exception as exc:  # noqa: BLE001 — transport failures are surfaced honestly
        raise ToolFailed(f"weather request failed: {exc}") from exc


def _configured_location() -> str:
    override = os.environ.get("AURA_DEFAULT_LOCATION", "").strip()
    if override:
        return override
    home = pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura"))
    path = home / "preferences.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        location = value.get("default_location") if isinstance(value, dict) else None
        if isinstance(location, str) and location.strip():
            return location.strip()
    except FileNotFoundError:
        pass
    except (OSError, UnicodeError, json.JSONDecodeError, AttributeError):
        # A broken preference must not crash the entire runtime. Use the safe
        # documented default and leave the underlying file for diagnostics.
        pass
    return _DEFAULT_LOCATION


def _number(value: object, field: str, *, integer: bool = True) -> int | float:
    try:
        number = float(value)  # wttr.in encodes numeric fields as strings
    except (TypeError, ValueError) as exc:
        raise ToolFailed(f"weather response field {field!r} is not numeric") from exc
    if not math.isfinite(number):
        raise ToolFailed(f"weather response field {field!r} is not finite")
    return int(number) if integer else number


class WeatherProbe:
    """`fetch` is injected in tests; None → the real stdlib fetch."""

    def __init__(self, fetch=None, default_location: str | None = None):
        self.fetch = fetch
        self.default_location = default_location

    def get_weather(self, location: str | None = None) -> dict:
        requested = (location or "").strip()
        loc = requested or (self.default_location or _configured_location()).strip()
        if not loc or len(loc) > 80 or any(ord(ch) < 32 for ch in loc):
            raise AuraError("location must be 1–80 safe characters", code=Code.E_SCHEMA_INVALID)
        url = _ENDPOINT.format(loc=quote(loc.replace(" ", "+"), safe="+"))
        raw = (self.fetch or _fetch)(url)
        try:
            data = json.loads(raw.decode("utf-8"))
            now = data["current_condition"][0]
            area = (data.get("nearest_area") or [{}])[0]
            place = (area.get("areaName") or [{}])[0].get("value", "") or loc
            country = (area.get("country") or [{}])[0].get("value", "")
            desc = (now.get("weatherDesc") or [{}])[0].get("value", "")
            temp_c = _number(now["temp_C"], "temp_C")
            feels_like_c = _number(now["FeelsLikeC"], "FeelsLikeC")
            humidity = _number(now["humidity"], "humidity")
            wind_kph = _number(now["windspeedKmph"], "windspeedKmph", integer=False)
            if not 0 <= humidity <= 100:
                raise ToolFailed("weather response humidity is outside 0–100 percent")
            if not isinstance(desc, str) or not desc.strip():
                raise ToolFailed("weather response has no condition description")
        except ToolFailed:
            raise
        except (UnicodeError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise ToolFailed(f"weather response could not be read: {exc}") from exc
        return {
            "location": str(place),
            "country": str(country),
            "temp_c": temp_c,
            "feels_like_c": feels_like_c,
            "desc": desc.strip(),
            "humidity": humidity,
            "wind_kph": wind_kph,
            "observed": str(now.get("localObsDateTime") or now.get("observation_time") or ""),
            "source": url,
        }
