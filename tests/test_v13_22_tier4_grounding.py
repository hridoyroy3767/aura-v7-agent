"""v13.22 — Tier 4 finalization: local grounding seam, ROI crop, snap-to-UIA,
and the PiP-lite foreground restore.

Tier 4's real-machine half (a GPU grounding model like UI-TARS, a separate
Windows session) cannot be built or proven in this sandbox — and is never
simulated. What ships here is everything interfaceable, pinned honestly:

1. a local grounder rung (loopback HTTP seam, `AURA_GROUNDING_URL`) that runs
   BEFORE the cloud vision rung and falls through on any miss/failure;
2. ROI cropping: pixel rungs see the foreground window's crop and map their
   coordinates back to full-frame space;
3. snap-to-element: a vision point landing on a real UIA element takes that
   element's exact centre;
4. PiP-lite: a passive `capture_window` restores the user's foreground window
   if the capture path moved it (intentional clicks are never restored).

No new verb: Tier 4 lives entirely inside the existing locate ladder.
"""
import io
import json
import urllib.error

import pytest

from myagent.errors import ToolFailed
from myagent.tools.executor import _capture_window
from myagent.tools.vision_control import (
    UiaAtPoint, VisionControl, make_http_grounder,
)

W, H = 160, 120


def solid(width=W, height=H, rgb=(30, 30, 30)):
    return bytes(rgb) * (width * height)


class Frames:
    def __init__(self, width=W, height=H, rgb=(30, 30, 30), origin=None):
        self.width, self.height, self.rgb = width, height, rgb
        if origin is not None:
            self.origin = origin

    def grab(self):
        return solid(self.width, self.height, self.rgb), self.width, self.height


class Pointer:
    def __init__(self):
        self.clicks = []

    def click_abs(self, x, y):
        self.clicks.append((x, y))
        return {"x": x, "y": y, "source": "fake"}


def vision_replies(*replies):
    calls = []

    def vision(png, prompt):
        calls.append((png, prompt))
        return replies[len(calls) - 1]

    return vision, calls


# ── 0. no new verb: Tier 4 is internal to the ladder ────────────────────────
def test_tier4_added_no_verb_and_no_voice_tool():
    from myagent.policy.policy import PolicyEngine

    assert len(PolicyEngine().registry) == 85   # unchanged by Tier 4 (v13.26.26 later added +2 field verbs)


# ── 1. coordinate normalization ─────────────────────────────────────────────
def test_norm_coord_accepts_unit_and_thousandths_only():
    norm = VisionControl._norm_coord
    assert norm(0.0) == 0.0 and norm(1.0) == 1.0 and norm(0.5) == 0.5
    assert norm(500) == 0.5 and norm(250) == 0.25 and norm(1000) == 1.0
    assert norm("0.25") == 0.25
    for bad in (1001, -1, -0.5, "soon", None, True, False, [0.5]):
        assert norm(bad) is None, bad


# ── 2. the local grounder rung ──────────────────────────────────────────────
def test_local_grounder_hit_answers_before_cloud_and_sends_nothing():
    vision, calls = vision_replies('{"found": true, "x": 900, "y": 900, "label": "cloud"}')
    seen = []

    def grounder(png, target):
        seen.append((png, target))
        return {"x": 0.25, "y": 0.5}

    control = VisionControl(frames=Frames(), vision=vision, pointer=Pointer(),
                            local_grounder=grounder)
    out = control.locate("the Save icon")
    assert out["found"] is True and out["method"] == "local-grounding"
    assert (out["x"], out["y"]) == (40, 60)            # 0.25*160, 0.5*120
    assert calls == []                                # cloud never asked
    assert seen and seen[0][1] == "the Save icon"
    assert out["attempts"][-1] == "local-grounding:found"
    assert out["snapped"] is False


def test_local_grounder_miss_failure_and_bad_coords_fall_through_honestly():
    cases = [
        (lambda png, t: None, "local:no-match"),
        (lambda png, t: (_ for _ in ()).throw(ToolFailed("grounding endpoint unreachable")),
         "local:ToolFailed"),
        (lambda png, t: {"x": "soon", "y": 0.5}, "local:bad-coords"),
        (lambda png, t: {"x": 5000, "y": 0.5}, "local:bad-coords"),
    ]
    for grounder, tag in cases:
        vision, calls = vision_replies('{"found": true, "x": 500, "y": 500, "label": "OK"}')
        control = VisionControl(frames=Frames(), vision=vision, pointer=Pointer(),
                                local_grounder=grounder)
        out = control.locate("OK button")
        assert out["method"] == "vision", tag
        assert tag in out["attempts"], (tag, out["attempts"])
        assert len(calls) == 1                        # cloud answered after all


# ── 3. the HTTP grounder seam ───────────────────────────────────────────────
class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_http_grounder_posts_frame_and_prompt_and_reads_the_point(monkeypatch):
    requests = []

    def fake_urlopen(request, timeout=None):
        requests.append((request, timeout))
        return _FakeResponse(json.dumps({"x": 0.25, "y": 750}).encode())

    import urllib.request

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    grounder = make_http_grounder("http://127.0.0.1:9/ground", timeout_s=3.0)
    hit = grounder(b"\x89PNG-fake", "the gear")
    assert hit == {"x": 0.25, "y": 750}
    request, timeout = requests[0]
    body = json.loads(request.data.decode())
    assert body["prompt"] == "the gear"
    assert body["image_b64"]                      # the frame really travelled
    assert timeout == 3.0


def test_http_grounder_transport_failure_is_a_named_failure_not_a_guess(monkeypatch):
    import urllib.request

    def dead(request, timeout=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", dead)
    grounder = make_http_grounder("http://127.0.0.1:9/ground")
    with pytest.raises(ToolFailed, match="grounding endpoint"):
        grounder(b"png", "the gear")


# ── 4. ROI cropping ─────────────────────────────────────────────────────────
def test_roi_crop_sends_the_smaller_frame_and_maps_coordinates_back():
    vision, calls = vision_replies('{"found": true, "x": 500, "y": 500, "label": "in" }')
    control = VisionControl(frames=Frames(), vision=vision, pointer=Pointer(),
                            window_rect=lambda: (10, 10, 90, 70))
    out = control.locate("thing inside the window")
    assert "80x60 pixels" in calls[0][1]           # the crop, not the full frame
    assert out["method"] == "vision"
    assert (out["x"], out["y"]) == (50, 40)        # (40,30) in crop + (10,10) offset
    assert out["roi"] == [10, 10, 90, 70]
    assert "roi:cropped" in out["attempts"]


def test_roi_full_frame_rect_never_crops():
    vision, calls = vision_replies('{"found": true, "x": 500, "y": 500, "label": "x"}')
    control = VisionControl(frames=Frames(), vision=vision, pointer=Pointer(),
                            window_rect=lambda: (0, 0, 160, 120))
    out = control.locate("anything")
    assert "160x120 pixels" in calls[0][1]
    assert "roi" not in out
    assert "roi:full" in out["attempts"]


def test_roi_degenerate_or_broken_rects_never_crop():
    for rect in (lambda: (10, 10, 20, 20),                       # tiny
                 lambda: None,
                 lambda: (_ for _ in ()).throw(RuntimeError("no window")),
                 lambda: ("a", "b", "c", "d")):
        vision, calls = vision_replies('{"found": true, "x": 500, "y": 500, "label": "x"}')
        control = VisionControl(frames=Frames(), vision=vision, pointer=Pointer(),
                                window_rect=rect)
        out = control.locate("anything")
        assert "160x120 pixels" in calls[0][1]
        assert "roi" not in out


def test_roi_with_negative_origin_maps_screen_abs_back_and_forth():
    # virtual-screen origin (-100, 0): the foreground window occupies screen
    # x -80..0 → frame x 20..100. The crop offset must use origin correctly.
    vision, calls = vision_replies('{"found": true, "x": 500, "y": 500, "label": "x"}')
    control = VisionControl(frames=Frames(origin=(-100, 0)), vision=vision,
                            pointer=Pointer(),
                            window_rect=lambda: (-80, 10, 0, 70))
    out = control.locate("anything in the window")
    assert "80x60 pixels" in calls[0][1]
    assert (out["x"], out["y"]) == (60, 40)        # crop (40,30) + frame offset (20,10)
    assert out["roi"] == [-80, 10, 0, 70]          # reported screen-absolute
    assert out["origin"] == [-100, 0]


# ── 5. snap-to-element ──────────────────────────────────────────────────────
def test_vision_point_on_a_real_element_snaps_to_its_exact_centre():
    vision, _ = vision_replies('{"found": true, "x": 500, "y": 500, "label": "blob"}')
    seen = []

    def uia_at(x, y):
        seen.append((x, y))
        return {"label": "Save", "rect": (48, 38, 64, 54)}

    control = VisionControl(frames=Frames(), vision=vision, pointer=Pointer(),
                            uia_at=uia_at)
    out = control.locate("the save thing")
    assert seen == [(80, 60)]                      # hit-tested at the vision point
    assert out["method"] == "vision"
    assert (out["x"], out["y"]) == (56, 46)        # the element's real centre
    assert out["snapped"] is True
    assert out["rect"] == [48, 38, 64, 54]
    assert out["label"] == "Save"


def test_snap_failure_leaves_the_vision_point_untouched():
    for uia_at in (lambda x, y: None,
                   lambda x, y: {"label": "x", "rect": None},
                   lambda x, y: (_ for _ in ()).throw(RuntimeError("uia gone"))):
        vision, _ = vision_replies('{"found": true, "x": 500, "y": 500, "label": "blob"}')
        control = VisionControl(frames=Frames(), vision=vision, pointer=Pointer(),
                                uia_at=uia_at)
        out = control.locate("thing")
        assert (out["x"], out["y"]) == (80, 60)
        assert out["snapped"] is False and "rect" not in out


def test_snap_centre_outside_the_frame_is_clamped_inside():
    vision, _ = vision_replies('{"found": true, "x": 100, "y": 500, "label": "blob"}')
    control = VisionControl(
        frames=Frames(), vision=vision, pointer=Pointer(),
        uia_at=lambda x, y: {"label": "Edge", "rect": (-60, 50, -20, 70)})
    out = control.locate("edge thing")
    assert out["x"] == 0 and out["y"] == 60        # clamped to frame edge
    assert out["snapped"] is True


def test_uia_at_point_wraps_the_backend_and_degrades_to_none():
    class El:
        name = "OK"
        rect = (1, 2, 3, 4)

    class Backend:
        def element_from_point(self, x, y):
            return El()

    assert UiaAtPoint(backend=Backend())(9, 9) == {"label": "OK", "rect": (1, 2, 3, 4)}

    class Broken:
        def element_from_point(self, x, y):
            raise RuntimeError("no uia")

    assert UiaAtPoint(backend=Broken())(9, 9) is None
    assert UiaAtPoint()(9, 9) is None              # no backend wired


# ── 6. PiP-lite: passive capture restores the foreground ───────────────────
class _Frame:
    def evidence(self):
        return {"window": "W"}


def _ns_broker(flips_to=None):
    class Broker:
        def capture(self, window, token):
            if flips_to is not None:
                flips_to["title"] = "Other Window"
            return _Frame()

    return Broker()


def test_capture_window_restores_foreground_when_the_capture_moved_it(monkeypatch):
    import myagent.perception.events as events
    import myagent.tools.window_manager as wm

    state = {"title": "Editor"}
    monkeypatch.setattr(events, "windows_foreground", lambda: state["title"])
    restored = []

    class FakeWindowManager:
        def find_window(self, token=None, **kw):
            return {"hwnd": 7} if token == "Editor" else None

        def set_foreground(self, hwnd):
            restored.append(hwnd)
            state["title"] = "Editor"
            return True

    monkeypatch.setattr(wm, "WindowManager", FakeWindowManager)

    class Ex:
        broker = _ns_broker(flips_to=state)

    ev = _capture_window(Ex(), {"window": "W", "session_token": "t"})
    assert ev["foreground_restored"] is True
    assert restored == [7]
    assert state["title"] == "Editor"


def test_capture_window_undisturbed_foreground_is_reported_not_touched(monkeypatch):
    import myagent.perception.events as events
    import myagent.tools.window_manager as wm

    state = {"title": "Editor"}
    monkeypatch.setattr(events, "windows_foreground", lambda: state["title"])

    class Exploding:
        def __init__(self):
            raise AssertionError("must not construct a WindowManager")

    monkeypatch.setattr(wm, "WindowManager", Exploding)

    class Ex:
        broker = _ns_broker()                      # capture leaves focus alone

    ev = _capture_window(Ex(), {"window": "W", "session_token": "t"})
    assert ev["foreground_restored"] is False      # readable, unchanged, reported


def test_capture_window_headless_keeps_the_evidence_shape_unchanged(monkeypatch):
    import myagent.perception.events as events

    monkeypatch.setattr(events, "windows_foreground", lambda: None)

    class Ex:
        broker = _ns_broker()

    ev = _capture_window(Ex(), {"window": "W", "session_token": "t"})
    assert "foreground_restored" not in ev         # pre-v13.22 shape preserved


# ── 7. wiring: the seams are actually connected ─────────────────────────────
def test_wiring_connects_every_tier4_seam():
    source = open("runtime/myagent/wiring.py").read()
    assert "AURA_GROUNDING_URL" in source
    assert "make_http_grounder" in source
    assert "UiaAtPoint" in source
    assert "local_grounder=" in source and "uia_at=" in source
    assert "window_rect=" in source
