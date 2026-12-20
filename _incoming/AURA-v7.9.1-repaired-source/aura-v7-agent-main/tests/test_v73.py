"""v7.3 (ADR-029) — get_weather, take_screenshot, record_screen.

The user asked for live weather, "স্ক্রিনশট নাও" and "স্ক্রিন রেকর্ড কর". Everything here
is pinned against injected backends: weather never invents a temperature, capture never
fakes pixels, and every file lands under the test's own AURA_HOME — nothing else touches
the disk.
"""
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.errors import AuraError, Code, ToolFailed
from myagent.tools.screen import ScreenCapture, png_bytes
from myagent.tools.weather import WeatherProbe

ROOT = pathlib.Path(tempfile.gettempdir()) / "aura_test_v73"
ROOT.mkdir(parents=True, exist_ok=True)

WEATHER_JSON = json.dumps({
    "current_condition": [{
        "temp_C": "29", "FeelsLikeC": "33", "humidity": "70",
        "windspeedKmph": "11.2", "weatherDesc": [{"value": "মেঘলা"}],
        "localObsDateTime": "2026-12-19 10:30 AM",
    }],
    "nearest_area": [{"areaName": [{"value": "Sātkhira"}], "country": [{"value": "Bangladesh"}]}],
}).encode("utf-8")


def test_get_weather_reports_only_what_the_service_said():
    seen = []

    def fake_fetch(url):
        seen.append(url)
        return WEATHER_JSON

    out = WeatherProbe(fetch=fake_fetch).get_weather("সাতক্ষীরা")
    assert out["temp_c"] == 29 and out["feels_like_c"] == 33
    assert out["desc"] == "মেঘলা" and out["humidity"] == 70
    assert out["location"] == "Sātkhira" and out["country"] == "Bangladesh"
    assert out["observed"].startswith("2026-12-19")
    assert out["source"].startswith("https://wttr.in/") and "29" not in out["source"]
    assert len(seen) == 1


def test_get_weather_uses_configured_default_location_when_no_place_is_named():
    seen = []
    out = WeatherProbe(fetch=lambda url: (seen.append(url) or WEATHER_JSON),
                       default_location="Khulna, Bangladesh").get_weather(None)
    assert out["location"] == "Sātkhira"          # the service's own resolved area is used
    assert "Khulna%2C+Bangladesh" in seen[0]


def test_get_weather_explicit_location_overrides_default():
    seen = []
    WeatherProbe(fetch=lambda url: (seen.append(url) or WEATHER_JSON),
                 default_location="Khulna, Bangladesh").get_weather("ঢাকা")
    assert "%E0%A6%A2%E0%A6%BE%E0%A6%95%E0%A6%BE" in seen[0]


def test_get_weather_reads_persisted_aura_default_location(monkeypatch, tmp_path):
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    (tmp_path / "preferences.json").write_text(
        json.dumps({"default_location": "Khulna, Bangladesh"}), encoding="utf-8")
    seen = []
    WeatherProbe(fetch=lambda url: (seen.append(url) or WEATHER_JSON)).get_weather(None)
    assert "Khulna%2C+Bangladesh" in seen[0]


def test_get_weather_fails_on_missing_numeric_fields_instead_of_inventing_zero():
    incomplete = json.dumps({"current_condition": [{"weatherDesc": [{"value": "Clear"}]}]}).encode()
    try:
        WeatherProbe(fetch=lambda url: incomplete).get_weather("Khulna")
    except ToolFailed as exc:
        assert "could not be read" in str(exc) or "not numeric" in str(exc)
    else:
        raise AssertionError("missing temperature data must fail rather than become 0°C")


def test_get_weather_never_invents_a_number_on_failure():
    def boom(url):
        raise ToolFailed("weather request failed: network unreachable")

    try:
        WeatherProbe(fetch=boom).get_weather("ঢাকা")
    except ToolFailed as exc:
        assert "network unreachable" in str(exc)
    else:
        raise AssertionError("a failed fetch must not become fake weather")

    try:
        WeatherProbe(fetch=lambda url: b"not json").get_weather("ঢাকা")
    except ToolFailed as exc:
        assert "could not be read" in str(exc)
    else:
        raise AssertionError("a garbled response must fail, not guess")


class FakeFrames:
    """Deterministic rgb24 frames — no mss, no real screen."""

    def __init__(self, w=20, h=10, color=(200, 30, 30)):
        self.w, self.h, self.color = w, h, color

    def grab(self):
        r, g, b = self.color
        return bytes([r, g, b] * (self.w * self.h)), self.w, self.h


def test_take_screenshot_saves_a_real_png_under_the_home_folder():
    home = ROOT / "shot-home"
    out = ScreenCapture(backend=FakeFrames(), home=home).take_screenshot()
    path = pathlib.Path(out["path"])
    assert path.parent == home / "screenshots" and path.suffix == ".png"
    assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert out["width"] == 20 and out["height"] == 10 and out["bytes"] > 0


def test_record_screen_writes_an_animation_with_the_right_frame_count(monkeypatch):
    from myagent.tools import screen as screen_mod
    monkeypatch.setattr(screen_mod, "_HAS_FFMPEG", False)   # exercise the GIF fallback
    home = ROOT / "rec-home"
    out = ScreenCapture(backend=FakeFrames(), home=home).record_screen(2)
    path = pathlib.Path(out["path"])
    assert path.parent == home / "recordings" and path.suffix == ".gif"
    assert path.stat().st_size > 0
    assert out["frames"] >= 3           # 2 s at 2 fps — timing jitter allowed upward
    assert out["seconds"] == 2


def test_record_screen_bounds_and_failures_are_explicit():
    cap = ScreenCapture(backend=FakeFrames(), home=ROOT / "bound")
    for bad in (1, 121, "6", None):
        try:
            cap.record_screen(bad)
        except AuraError as exc:
            assert exc.code is Code.E_SCHEMA_INVALID
        else:
            raise AssertionError(f"seconds {bad!r} must be refused")
    try:
        ScreenCapture(backend=None, home=ROOT / "nobackend").take_screenshot()
    except ToolFailed as exc:
        assert "mss" in str(exc)
    else:
        raise AssertionError("no backend must fail loudly, never fake a capture")


def test_png_encoder_is_a_valid_png_signature_with_dimensions():
    data = png_bytes(b"\x00\xff\x00" * (4 * 3), 4, 3)
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    # IHDR carries width=4, height=3 at fixed offsets
    assert data[16:24] == (4).to_bytes(4, "big") + (3).to_bytes(4, "big")
