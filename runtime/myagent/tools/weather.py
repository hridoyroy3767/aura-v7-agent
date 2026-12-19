"""v7.3 — `get_weather`: live weather with no API key.

"আজকের আবহাওয়া কি?" deserves a real answer from the sky, not a search page and not a
guess. wttr.in serves a plain JSON snapshot keyed only by place name (or the caller's IP
when no place is given) and needs no credential — the same keyless-first rule as ADR-026.

Honesty rules: the answer carries the source URL and the observation time the service
reports; a transport or parse failure is `E_TOOL_FAILED` naming the cause — never a
plausible-looking temperature invented here.
"""
from __future__ import annotations

import json
from urllib.parse import quote
from urllib import request as urlrequest

from ..errors import AuraError, Code, ToolFailed

_ENDPOINT = "https://wttr.in/{loc}?format=j1&lang=bn"
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) aura-v7-weather/1.0"


def _fetch(url: str) -> bytes:
    req = urlrequest.Request(url, headers={"User-Agent": _UA})
    try:
        with urlrequest.urlopen(req, timeout=12.0) as resp:   # noqa: S310 — https URL we built
            if getattr(resp, "status", 200) >= 400:
                raise ToolFailed(f"weather endpoint returned HTTP {resp.status}")
            return resp.read()
    except ToolFailed:
        raise
    except Exception as exc:                # noqa: BLE001 — any transport failure, honestly named
        raise ToolFailed(f"weather request failed: {exc}") from exc


class WeatherProbe:
    """`fetch` is injected in tests; None → the real stdlib fetch."""

    def __init__(self, fetch=None):
        self.fetch = fetch

    def get_weather(self, location: str | None = None) -> dict:
        loc = (location or "").strip()
        if len(loc) > 80:
            raise AuraError(f"location {loc[:20]!r}… too long (80 chars max)", code=Code.E_SCHEMA_INVALID)
        url = _ENDPOINT.format(loc=quote(loc.replace(" ", "+"), safe="+") if loc else "")
        raw = (self.fetch or _fetch)(url)
        try:
            data = json.loads(raw.decode("utf-8"))
            now = data["current_condition"][0]
            area = (data.get("nearest_area") or [{}])[0]
            place = (area.get("areaName") or [{}])[0].get("value", "") or loc or "auto"
            country = (area.get("country") or [{}])[0].get("value", "")
            desc = (now.get("weatherDesc") or [{}])[0].get("value", "")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ToolFailed(f"weather response could not be read: {exc}") from exc
        return {
            "location": place,
            "country": country,
            "temp_c": int(now.get("temp_C", 0)),
            "feels_like_c": int(now.get("FeelsLikeC", 0)),
            "desc": desc,
            "humidity": int(now.get("humidity", 0)),
            "wind_kph": float(now.get("windspeedKmph", 0.0)),
            "observed": str(now.get("localObsDateTime") or now.get("observation_time", "")),
            "source": url,
        }
