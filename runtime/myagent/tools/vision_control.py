"""v13.0 — vision-based screen control: see the screen, then act on what is there.

The user's requirement, stated plainly: screen control must work by *vision* — say
"click the Settings gear" (in Bangla or English), AURA looks at the screen, finds
the thing, clicks it, and reports what actually happened.

v13.1 — upgraded after studying the projects the user pointed at
(Self-Operating Computer's grid overlay + OCR hash-map of clickable elements, and
the published computer-use accuracy guidance):

* **A locate ladder, cheapest and most exact first.** (1) If the target's own text
  is visible in the foreground window's accessibility (UIA) tree, its real
  rectangle is used directly — exact pixels, **no AI call, no pixels leave the
  machine**. (2) Otherwise the vision model answers in thousandths of the image.
  (3) If the model cannot localise from raw pixels, the frame is redrawn with a
  labelled A1–H6 **grid overlay** and the model names a cell — the trick that made
  Self-Operating Computer's clicks land. Every rung reports itself (`method`), and
  every rung can fail honestly; nothing ever guess-clicks.
* **Screenshot space and click space are the same space.** The frame backend may
  report the captured screen origin (multi-monitor virtual screens have negative
  left/top); the pointer offset uses it, so a click can no longer land one monitor
  away from where the model pointed.

Design rules, the same honesty contract as every other verb in this runtime:

* **Injected backends, or a loud refusal.** Pixels come from a `FrameSource`
  (`grab() -> (rgb, w, h)`); the looking is done by the AI router's
  `describe_image`; the acting is done by a `PointerBackend`
  (`click_abs(x, y)`, `type_text(text)`). The real ones are Windows-only and
  import-guarded; without them every method raises `E_TOOL_FAILED` naming
  exactly what is missing — never a fabricated click.
* **Coordinates are normalised at the model boundary.** The vision model answers
  in thousandths of the image (0–1000 on each axis), so the reply is independent
  of how the frame was captured or downscaled; this module converts to real screen
  pixels using the captured frame's own size, and the prompt states that exact
  size so the model can ground its answer.
* **A locate that finds nothing fails honestly.** `found: false` from the model
  is a `ToolFailed` that quotes what was searched for — not a random click.
* **Vision is opt-in and policy-gated.** Both verbs are R2: the pixels leave
  the machine only for the one vision call the user's own command asked for,
  and the click/type runs on that instruction (no approval card exists) —
  the same gate as `click_at` / `type_keys`.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from ..errors import AuraError, Code, ToolFailed

#: the vision model must answer with ONE strict JSON object and nothing else.
_LOCATE_PROMPT = (
    "You are looking at a screenshot of the user's own Windows desktop. "
    "The image is {w}x{h} pixels. "
    "Find the UI element the user described. Answer with ONLY one JSON object, "
    "no other text: "
    '{{"found": true|false, "x": <integer>, "y": <integer>, "label": "<short name>"}} '
    "where x is the horizontal position of the element's CENTER and y the vertical "
    "position, both in THOUSANDTHS of the image width/height (0-1000). "
    "If the element is not visible, answer "
    '{{"found": false, "x": 0, "y": 0, "label": ""}}. '
    "Say found=false rather than guessing."
)

#: v13.1 — the grid-overlay fallback: the same screenshot, redrawn with labelled
#: cells. Naming a cell is a far easier grounding task for a vision model than
#: raw coordinates (Self-Operating Computer's proven trick).
_GRID_PROMPT = (
    "You are looking at a screenshot of the user's own Windows desktop with a "
    "grid overlay of {cols} columns (letters A-{lastcol}) and {rows} rows "
    "(numbers 1-{rows}). Every cell is labelled in its top-left corner. "
    "Find the UI element the user described. Answer with ONLY one JSON object, "
    'no other text: {{"cell": "<label such as C4>"}} where the label is the cell '
    "that CONTAINS the element's center. If the element is not visible in any "
    'cell, answer {{"cell": ""}}. Answer with an empty cell rather than guessing.'
)

_JSON_BLOCK = re.compile(r"\{[^{}]*\}", re.S)

MAX_TARGET_CHARS = 200
MAX_TYPE_CHARS = 500

# ── v13.1 grid overlay (pure stdlib: raw RGB in, raw RGB out) ────────────────
GRID_COLS = 8
GRID_ROWS = 6
#: 3x5 pixel glyphs — enough for the cell labels A1..H6 and nothing else.
_FONT: dict[str, tuple[str, ...]] = {
    "A": ("010", "101", "111", "101", "101"), "B": ("110", "101", "110", "101", "110"),
    "C": ("011", "100", "100", "100", "011"), "D": ("110", "101", "101", "101", "110"),
    "E": ("111", "100", "110", "100", "111"), "F": ("111", "100", "110", "100", "100"),
    "G": ("011", "100", "101", "101", "011"), "H": ("101", "101", "111", "101", "101"),
    "1": ("010", "110", "010", "010", "111"), "2": ("110", "001", "010", "100", "111"),
    "3": ("110", "001", "010", "001", "110"), "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "110", "001", "110"), "6": ("011", "100", "110", "101", "010"),
}
#: grid line colour — high-contrast magenta, present in almost no UI chrome
_GRID_LINE = (255, 0, 255)
_LABEL_BG = (0, 0, 0)
_LABEL_FG = (255, 255, 255)


def _set_px(buf: bytearray, w: int, h: int, x: int, y: int, rgb: tuple[int, int, int]) -> None:
    if 0 <= x < w and 0 <= y < h:
        i = (y * w + x) * 3
        buf[i], buf[i + 1], buf[i + 2] = rgb


def _draw_text(buf: bytearray, w: int, h: int, x0: int, y0: int, text: str) -> None:
    """Draw `text` in the built-in 3x5 font at 2x scale on a black plate."""
    s = 2
    tw = len(text) * 4 * s + 2
    th = 5 * s + 2
    for yy in range(y0, y0 + th):
        for xx in range(x0, x0 + tw):
            _set_px(buf, w, h, xx, yy, _LABEL_BG)
    cx = x0 + 1
    for ch in text:
        glyph = _FONT.get(ch)
        if glyph is not None:
            for ry, row in enumerate(glyph):
                for rx, bit in enumerate(row):
                    if bit == "1":
                        for dy in range(s):
                            for dx in range(s):
                                _set_px(buf, w, h, cx + rx * s + dx, y0 + 1 + ry * s + dy, _LABEL_FG)
        cx += 4 * s


def draw_grid(rgb: bytes, w: int, h: int, cols: int = GRID_COLS, rows: int = GRID_ROWS) -> bytes:
    """Redraw the frame with labelled A1..H6 cells. Deterministic and offline."""
    if not rgb or w <= 0 or h <= 0 or len(rgb) < w * h * 3:
        raise ToolFailed("cannot draw a grid on an empty frame")
    buf = bytearray(rgb[: w * h * 3])
    for c in range(1, cols):                      # vertical lines
        x = round(c * w / cols)
        for y in range(h):
            _set_px(buf, w, h, x, y, _GRID_LINE)
    for r in range(1, rows):                      # horizontal lines
        y = round(r * h / rows)
        for x in range(w):
            _set_px(buf, w, h, x, y, _GRID_LINE)
    for r in range(rows):                         # one label per cell
        for c in range(cols):
            label = f"{chr(ord('A') + c)}{r + 1}"
            _draw_text(buf, w, h, round(c * w / cols) + 2, round(r * h / rows) + 2, label)
    return bytes(buf)


def cell_center(cell: str, w: int, h: int, cols: int = GRID_COLS, rows: int = GRID_ROWS) -> tuple[int, int]:
    """'C4' → the real pixel at the centre of that cell. Invalid → ToolFailed."""
    m = re.fullmatch(r"\s*([A-Za-z])\s*(\d+)\s*", cell or "")
    if m is None:
        raise ToolFailed(f"the vision answer named no usable cell ({cell!r}) — the screen was not touched")
    ci = ord(m.group(1).upper()) - ord("A")
    ri = int(m.group(2)) - 1
    if not (0 <= ci < cols and 0 <= ri < rows):
        raise ToolFailed(f"the vision answer named cell {cell!r} outside the A1-"
                         f"{chr(ord('A') + cols - 1)}{rows} grid — the screen was not touched")
    return round((ci + 0.5) * w / cols), round((ri + 0.5) * h / rows)


class FrameSource(Protocol):
    """The captured screen: raw rgb rows plus its real pixel size.

    A source may also expose `origin` — the (left, top) of the captured area in
    virtual-screen pixels (mss monitors[0] can start at negative coordinates on a
    multi-monitor desk). Absent origin means (0, 0): a single primary screen."""

    def grab(self) -> tuple[bytes, int, int]: ...


class PointerBackend(Protocol):
    """Screen-absolute mouse + keyboard. The real one is `WindowsPointerBackend`."""

    def click_abs(self, x: int, y: int) -> dict: ...
    def type_text(self, text: str) -> dict: ...

    def double_click_abs(self, x: int, y: int) -> dict:
        """Default: two click_abs presses back-to-back (one interval apart is
        still inside the OS double-click window when issued immediately)."""
        first = self.click_abs(x, y)
        second = self.click_abs(x, y)
        return {**first, "clicks": 2, "source": second.get("source", "pointer") + "+again"}


def _abs_mouse_coords(x: int, y: int, origin: tuple[int, int],
                      size: tuple[int, int]) -> tuple[int, int]:
    """Pixels → SendInput ABSOLUTE|VIRTUALDESK units (0..65535 spanned over
    the whole virtual screen). Pure arithmetic so it is testable anywhere;
    the Win32 struct batch that carries it lives in `_send_input_clicks`."""
    ox, oy = origin
    w, h = size
    dx = round((x - ox) * 65535 / max(1, w - 1))
    dy = round((y - oy) * 65535 / max(1, h - 1))
    return min(65535, max(0, dx)), min(65535, max(0, dy))


def _input_structs():
    """The Win32 INPUT/MOUSEINPUT layout SendInput expects (x64: INPUT=40
    bytes — pinned by test). Built lazily so importing this module never
    touches ctypes, matching the backend's import discipline."""
    import ctypes

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", ctypes.c_int32), ("dy", ctypes.c_int32),
                    ("mouseData", ctypes.c_uint32), ("dwFlags", ctypes.c_uint32),
                    ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", ctypes.c_uint16), ("wScan", ctypes.c_uint16),
                    ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", ctypes.c_uint32), ("wParamL", ctypes.c_uint16),
                    ("wParamH", ctypes.c_uint16)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_uint32), ("u", _INPUTUNION)]

    return INPUT


def _send_input_clicks(x: int, y: int, clicks: int) -> None:  # pragma: no cover - Windows only
    """One atomic SendInput batch: absolute move + N down/up pairs.

    Replaces the separate cursor-position call plus the legacy
    mouse-event API (v13.28): the move and the press are inserted
    together, and SendInput's return count is verified — the old API
    reported nothing, so a refused click
    (UIPI/secure desktop) could pass as success. A partial insert raises
    ToolFailed instead of claiming a click that never happened."""
    import ctypes

    INPUT = _input_structs()
    u32 = ctypes.windll.user32
    u32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int]
    u32.SendInput.restype = ctypes.c_uint
    getm = u32.GetSystemMetrics
    origin = (getm(76), getm(77))        # SM_XVIRTUALSCREEN / SM_YVIRTUALSCREEN
    size = (getm(78), getm(79))          # SM_CXVIRTUALSCREEN / SM_CYVIRTUALSCREEN
    dx, dy = _abs_mouse_coords(int(x), int(y), origin, size)
    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
    MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x8000, 0x4000

    def _mouse(flags: int, mx: int = 0, my: int = 0) -> INPUT:
        inp = INPUT()
        inp.type = 0                      # INPUT_MOUSE
        inp.u.mi.dx, inp.u.mi.dy = mx, my
        inp.u.mi.dwFlags = flags
        return inp

    batch = [_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_VIRTUALDESK | MOUSEEVENTF_ABSOLUTE, dx, dy)]
    for _ in range(clicks):
        batch.append(_mouse(MOUSEEVENTF_LEFTDOWN))
        batch.append(_mouse(MOUSEEVENTF_LEFTUP))
    arr = (INPUT * len(batch))(*batch)
    sent = u32.SendInput(len(batch), arr, ctypes.sizeof(INPUT))
    if sent != len(batch):
        raise ToolFailed(
            f"Windows refused the click at ({int(x)}, {int(y)}) — SendInput "
            f"inserted {sent} of {len(batch)} inputs; the screen was not clicked")


@dataclass
class WindowsPointerBackend:
    """Real OS pointer. Windows only; every import happens inside the method."""

    def click_abs(self, x: int, y: int) -> dict:  # pragma: no cover - Windows only
        _send_input_clicks(int(x), int(y), clicks=1)
        return {"x": int(x), "y": int(y), "source": "user32.SendInput (atomic move+click)"}

    def double_click_abs(self, x: int, y: int) -> dict:  # pragma: no cover - Windows only
        _send_input_clicks(int(x), int(y), clicks=2)
        return {"x": int(x), "y": int(y), "clicks": 2,
                "source": "user32.SendInput x2 in one batch (double)"}

    def type_text(self, text: str) -> dict:  # pragma: no cover - Windows only
        from pywinauto.keyboard import send_keys

        send_keys(text, with_spaces=True, pause=0.02)
        return {"chars": len(text), "source": "pywinauto.send_keys"}


def parse_locate_reply(raw: str, width: int, height: int) -> dict:
    """Turn the vision model's answer into real screen coordinates.

    Accepts the first JSON object in the reply (models sometimes wrap it in
    prose). Out-of-range thousandths are clamped into the image; a malformed
    answer is an honest failure, never a click at (0, 0).
    """
    match = _JSON_BLOCK.search(raw or "")
    if match is None:
        raise ToolFailed("the vision answer had no JSON object — the screen was not touched")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise ToolFailed("the vision answer was not valid JSON — the screen was not touched") from exc
    if not isinstance(data, dict) or not isinstance(data.get("found"), bool):
        raise ToolFailed("the vision answer was missing 'found' — the screen was not touched")
    if not data["found"]:
        return {"found": False, "x": 0, "y": 0, "label": str(data.get("label") or "")}
    try:
        tx = int(data.get("x", -1))
        ty = int(data.get("y", -1))
    except (TypeError, ValueError) as exc:
        raise ToolFailed("the vision answer had no usable coordinates — the screen was not touched") from exc
    if not (0 <= tx <= 1000 and 0 <= ty <= 1000):
        raise ToolFailed("the vision answer was out of the image bounds — the screen was not touched")
    px = round(tx / 1000 * width)
    py = round(ty / 1000 * height)
    return {"found": True, "x": px, "y": py,
            "label": str(data.get("label") or "")[:120],
            "tx": tx, "ty": ty}


def parse_cell_reply(raw: str) -> dict:
    """Turn the grid model's answer into a cell label — found, empty, or honest failure.

    Accepts the first JSON object in the reply; `{"cell": ""}` is a truthful
    "not visible". Anything else malformed raises `ToolFailed`."""
    match = _JSON_BLOCK.search(raw or "")
    if match is None:
        raise ToolFailed("the grid answer had no JSON object — the screen was not touched")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise ToolFailed("the grid answer was not valid JSON — the screen was not touched") from exc
    if not isinstance(data, dict):
        raise ToolFailed("the grid answer was missing 'cell' — the screen was not touched")
    if "cell" not in data:
        # A model that answered with the locate schema instead ("found": false)
        # has still said, honestly, that it cannot see the target.
        if data.get("found") is False:
            return {"found": False, "cell": ""}
        raise ToolFailed("the grid answer was missing 'cell' — the screen was not touched")
    cell = data.get("cell")
    if cell is None or (isinstance(cell, str) and not cell.strip()):
        return {"found": False, "cell": ""}
    if not isinstance(cell, str):
        raise ToolFailed("the grid answer's 'cell' was not text — the screen was not touched")
    return {"found": True, "cell": cell.strip()}


@dataclass
class UiaTextFinder:
    """v13.1 — the real text fast path: the foreground window's own UIA tree.

    Read-only. Finds the one visible element whose own text matches the target
    (see `windows_uia.pick_text_match`) and reports its screen rectangle, so a
    click on a labelled control needs no AI call and sends no pixels anywhere.
    Every failure here is a plain exception the locate ladder records and steps
    over — it never blocks or fakes anything."""

    backend: Any = None            # WindowsUiaBackend-shaped (find_text_rect)
    foreground_title: Callable[[], str | None] | None = None

    def find(self, target: str) -> dict | None:
        if self.backend is None:
            raise ToolFailed("no UIA backend installed (needs Windows: pywinauto)")
        title = None
        if self.foreground_title is not None:
            title = self.foreground_title()
        if not title:
            raise ToolFailed("no foreground window title is readable")
        snap = self.backend.find_text_rect(title, target)
        if snap is None:
            return None
        rect = getattr(snap, "rect", None)
        if rect is None and isinstance(snap, dict):
            rect = snap.get("rect")
        label = getattr(snap, "name", None) or (snap.get("name") if isinstance(snap, dict) else None)
        return {"label": label or target, "rect": tuple(rect) if rect is not None else None}


def make_http_grounder(url: str, *, timeout_s: float = 20.0):
    """v13.22 Tier 4 — the local grounding-model seam.

    Builds a grounder callable `(png_bytes, target) -> {"x","y"} | None` that
    POSTs the frame to a LOCAL endpoint (loopback by default, e.g. a UI-TARS /
    OmniParser-class server on the user's own GPU) and reads back one point.
    Protocol: POST JSON {"image_b64": ..., "prompt": target}; reply
    {"x": 0..1|"500", "y": ...} (either 0..1 or thousandths — `_norm_coord`
    settles it). Loopback-oriented, hard timeout, every transport failure
    raises ToolFailed so the ladder records it and falls through to the cloud
    rungs — never a simulated coordinate. Enable with AURA_GROUNDING_URL in
    the environment; unset = the ladder behaves exactly as before."""
    import base64
    import json as _json
    import urllib.request

    def grounder(png: bytes, target: str) -> dict | None:
        body = _json.dumps({"image_b64": base64.b64encode(png).decode("ascii"),
                            "prompt": target}).encode("utf-8")
        request = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json"},
            method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as resp:  # noqa: S310
                payload = _json.loads(resp.read().decode("utf-8", "replace"))
        except Exception as exc:
            raise ToolFailed(f"grounding endpoint unreachable ({type(exc).__name__})") from exc
        if not isinstance(payload, dict):
            return None
        return {"x": payload.get("x"), "y": payload.get("y")}

    return grounder


@dataclass
class UiaAtPoint:
    """v13.22 Tier 4 — the snap-to-element hit test: UIA element_at(point) →
    {"label", "rect"} | None. Wraps the real `element_from_point` backend
    call; any failure degrades to None (the vision point stands)."""

    backend: object = None

    def __call__(self, x: int, y: int) -> dict | None:
        if self.backend is None:
            return None
        try:
            element = self.backend.element_from_point(x, y)
        except Exception:  # noqa: BLE001 — snapping never gates the click
            return None
        if element is None:
            return None
        label = getattr(element, "name", None) or ""
        rect = getattr(element, "rect", None)
        if rect is None:
            return {"label": str(label), "rect": None}
        return {"label": str(label), "rect": tuple(rect)}


@dataclass
class VisionControl:
    """See → locate → act. Every backend is injected; nothing is ever simulated."""

    frames: FrameSource | None = None
    vision: Callable[[bytes, str], str] | None = None
    pointer: PointerBackend | None = None
    #: v13.1 — optional text fast path: `target -> {"label", "rect": (l, t, r, b)}`
    #: or None. The real one reads the foreground window's UIA tree; a missing or
    #: failing finder only skips the rung — the vision ladder still runs.
    uia_find: Callable[[str], dict | None] | None = None
    #: v13.22 Tier 4 — optional LOCAL grounding model: `(png, target) ->
    #: {"x","y"} normalized 0..1 | None`. Runs BEFORE the cloud vision rung;
    #: raising/None just skips to the cloud ladder (attempts log says so).
    #: `make_http_grounder(url)` builds one from AURA_GROUNDING_URL.
    local_grounder: Callable[[bytes, str], dict | None] | None = None
    #: v13.26.47 (audit V-02) — optional OCR backend with read_boxes(png):
    #: when cloud vision is down (dead providers), the ladder's LAST rung
    #: finds the target as literal on-screen text and clicks its centre.
    #: Text-only backends (no read_boxes) simply skip the rung.
    ocr: Any = None
    #: v13.22 Tier 4 — UIA hit-test for snap-to-element: `(screen_x, screen_y)
    #: -> {"label", "rect"} | None`. A vision point landing on a real element
    #: is replaced by that element's exact rect centre.
    uia_at: Callable[[int, int], dict | None] | None = None
    #: v13.22 Tier 4 — foreground window rect (screen-abs l,t,r,b) for ROI
    #: cropping: pixel rungs then see a smaller, sharper image and their
    #: coordinates map back. None/full-frame rects keep today's behaviour.
    window_rect: Callable[[], tuple | None] | None = None

    def _require_frames(self) -> FrameSource:
        if self.frames is None:
            raise ToolFailed("screen capture is not installed (needs Windows: mss)")
        return self.frames

    def _require_vision(self) -> Callable[[bytes, str], str]:
        if self.vision is None:
            raise ToolFailed(
                "no vision-capable AI provider is configured — add a Gemini API key "
                "(Settings → Providers) so AURA can look at the screen")
        return self.vision

    def _require_pointer(self) -> PointerBackend:
        if self.pointer is None:
            raise ToolFailed("no pointer/keyboard backend installed (needs Windows)")
        return self.pointer

    def _origin(self) -> tuple[int, int]:
        """Where the captured frame starts in virtual-screen pixels. (0,0) unless
        the frame source (or its backend) reports a real origin."""
        frames = self.frames
        for holder in (frames, getattr(frames, "backend", None)):
            if holder is None:
                continue
            origin = getattr(holder, "origin", None)
            if callable(origin):
                try:
                    origin = origin()
                except Exception:  # noqa: BLE001 — an unreadable origin is (0, 0)
                    continue
            if (isinstance(origin, (tuple, list)) and len(origin) == 2
                    and all(isinstance(v, int) for v in origin)):
                return int(origin[0]), int(origin[1])
        return 0, 0

    def _grab_frame(self) -> tuple[bytes, int, int]:
        # P0.2: wiring hands VisionControl the ScreenCapture (not a raw
        # FrameBackend) — accept its protocol-shaped grab_rgb() as well as a
        # bare backend's grab(). (runtime-5.log showed the AttributeError.)
        src = self._require_frames()
        if hasattr(src, "grab_rgb"):
            rgb, width, height = src.grab_rgb()
        else:
            rgb, width, height = src.grab()
        if not rgb or width <= 0 or height <= 0:
            raise ToolFailed("the screen capture returned no pixels — nothing was done")
        return rgb, int(width), int(height)

    def _grab_png(self) -> tuple[bytes, int, int]:
        from .screen import png_bytes

        rgb, width, height = self._grab_frame()
        return png_bytes(rgb, width, height), width, height

    # ── v13.1: the locate ladder ─────────────────────────────────────────────
    def _try_uia(self, target: str, width: int, height: int) -> dict | str:
        """Rung 1 — the target's own visible text in the UIA tree. Returns a
        located dict, or a short reason string for the attempts log."""
        if self.uia_find is None:
            return "uia:unavailable"
        try:
            hit = self.uia_find(target)
        except Exception as exc:  # noqa: BLE001 — the fast path never blocks the ladder
            return f"uia:{str(exc)[:80]}"
        if not hit:
            return "uia:no-match"
        rect = hit.get("rect") if isinstance(hit, dict) else None
        if not (isinstance(rect, (tuple, list)) and len(rect) == 4
                and all(isinstance(v, (int, float)) for v in rect)):
            return "uia:no-rect"
        left, top, right, bottom = (int(v) for v in rect)
        if right <= left or bottom <= top:
            return "uia:empty-rect"
        origin_x, origin_y = self._origin()
        # UIA rectangles are already screen-absolute; express them in frame space.
        cx = max(0, min(width - 1, (left + right) // 2 - origin_x))
        cy = max(0, min(height - 1, (top + bottom) // 2 - origin_y))
        return {"found": True, "x": cx, "y": cy,
                "label": str(hit.get("label") or target)[:120],
                "method": "uia", "rect": [left, top, right, bottom]}

    @staticmethod
    def _norm_coord(value) -> float | None:
        """A grounder coordinate in 0..1 (or thousandths ≤1000) → 0..1 float."""
        if isinstance(value, bool):
            return None
        try:
            v = float(value)
        except (TypeError, ValueError):
            return None
        if 0.0 <= v <= 1.0:
            return v
        if 1.0 < v <= 1000.0:
            return v / 1000.0
        return None

    def _try_local(self, target: str, png: bytes, width: int, height: int) -> dict | str:
        """Rung 1.5 (Tier 4) — the local grounding model, when one is wired.
        Returns a located dict (frame coords) or a short attempts reason."""
        if self.local_grounder is None:
            return "local:unavailable"
        try:
            hit = self.local_grounder(png, target)
        except Exception as exc:  # noqa: BLE001 — a dead local model never blocks the ladder
            return f"local:{type(exc).__name__}"
        if not hit:
            return "local:no-match"
        nx = self._norm_coord(hit.get("x") if isinstance(hit, dict) else None)
        ny = self._norm_coord(hit.get("y") if isinstance(hit, dict) else None)
        if nx is None or ny is None:
            return "local:bad-coords"
        return {"found": True,
                "x": max(0, min(width - 1, int(nx * width))),
                "y": max(0, min(height - 1, int(ny * height))),
                "label": target, "method": "local-grounding"}

    def _try_ocr_boxes(self, target: str, png: bytes, width: int, height: int) -> dict | str:
        """Last rung (v13.26.47, audit V-02): literal on-screen text via OCR
        word boxes — no AI provider involved, nothing leaves the machine.
        Returns a located dict (frame coords, box centre) or an attempts
        reason. Ranking: exact text > whole-word > substring (reading
        order breaks ties)."""
        reader = self.ocr
        read_boxes = getattr(reader, "read_boxes", None) if reader is not None else None
        if not callable(read_boxes):
            return "ocr:no-boxes"
        try:
            boxes = read_boxes(png) or []
        except Exception as exc:  # noqa: BLE001 — OCR failure never blocks honesty
            return f"ocr:{type(exc).__name__}"
        needle = target.casefold().strip()
        if not needle or not boxes:
            return "ocr:not-found"

        def rank(box: dict) -> int:
            text = str(box.get("text") or "").casefold()
            if text == needle:
                return 0
            if f" {needle} " in f" {text} " or needle in text.split():
                return 1
            return 2

        cands = [b for b in boxes if needle in str(b.get("text") or "").casefold()]
        if not cands:
            return "ocr:not-found"
        best = min(cands, key=rank)
        cx = int(float(best.get("x", 0)) + float(best.get("w", 0)) / 2)
        cy = int(float(best.get("y", 0)) + float(best.get("h", 0)) / 2)
        return {"found": True,
                "x": max(0, min(width - 1, cx)),
                "y": max(0, min(height - 1, cy)),
                "label": str(best.get("text") or target),
                "method": "ocr-text"}

    def _snap(self, found: dict, origin_x: int, origin_y: int) -> dict:
        """Tier 4 snap-to-element: a pixel-rung point that lands on a real
        UIA element is replaced by that element's exact centre. Any failure
        leaves the vision point untouched (snapped stays False)."""
        found["snapped"] = False
        if self.uia_at is None:
            return found
        try:
            hit = self.uia_at(int(found["x"]) + origin_x, int(found["y"]) + origin_y)
        except Exception:  # noqa: BLE001 — snapping is an upgrade, never a gate
            return found
        rect = (hit or {}).get("rect") if isinstance(hit, dict) else None
        if not (isinstance(rect, (tuple, list)) and len(rect) == 4
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in rect)):
            return found
        left, top, right, bottom = (int(v) for v in rect)
        if right <= left or bottom <= top:
            return found
        width, height = int(found.get("width") or 0), int(found.get("height") or 0)
        cx = (left + right) // 2 - origin_x
        cy = (top + bottom) // 2 - origin_y
        if width > 0:
            cx = max(0, min(width - 1, cx))
        if height > 0:
            cy = max(0, min(height - 1, cy))
        found.update({"x": cx, "y": cy, "rect": [left, top, right, bottom],
                      "snapped": True})
        label = str((hit or {}).get("label") or "").strip()
        if label:
            found["label"] = label[:120]
        return found

    def _roi_rect(self, width: int, height: int,
                  origin_x: int, origin_y: int) -> tuple[int, int, int, int] | None:
        """Foreground-window ROI in FRAME coords, or None for the full frame.
        Only a clearly-smaller region crops (≥85% of the frame gains nothing
        and loses context); tiny/degenerate rects never crop."""
        if self.window_rect is None:
            return None
        try:
            rect = self.window_rect()
        except Exception:  # noqa: BLE001
            return None
        if not (isinstance(rect, (tuple, list)) and len(rect) == 4
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in rect)):
            return None
        left = max(0, int(rect[0]) - origin_x)
        top = max(0, int(rect[1]) - origin_y)
        right = min(width, int(rect[2]) - origin_x)
        bottom = min(height, int(rect[3]) - origin_y)
        rw, rh = right - left, bottom - top
        if rw < 40 or rh < 40:
            return None
        if rw * rh >= 0.85 * width * height:
            return None
        return left, top, right, bottom

    def locate(self, target: str) -> dict:
        """Find `target` on the current screen. Read-only — acts on nothing.

        v13.1 ladder: accessibility text first (exact, offline, private), then
        vision in thousandths, then the labelled-grid fallback. v13.22 Tier 4
        adds, around the pixel rungs: ROI cropping to the foreground window,
        an optional local grounding model (Rung 1.5, loopback only), and
        snap-to-element (a vision point on a real UIA element takes that
        element's exact centre). The result says which rung answered
        (`method`) and what each rung did (`attempts`)."""
        if not isinstance(target, str) or not target.strip():
            raise AuraError("describe what to find on the screen", code=Code.E_SCHEMA_INVALID)
        target = target.strip()[:MAX_TARGET_CHARS]
        attempts: list[str] = []

        # Rung 0 — one capture shared by every pixel rung below.
        rgb, width, height = self._grab_frame()
        origin_x, origin_y = self._origin()

        # Rung 1 — the on-screen text itself (no AI, nothing leaves the machine).
        uia = self._try_uia(target, width, height)
        if isinstance(uia, dict):
            uia.update({"target": target, "width": width, "height": height,
                        "origin": [origin_x, origin_y], "attempts": attempts + ["uia:found"]})
            return uia
        attempts.append(uia)

        # Tier 4 ROI: pixel rungs see the foreground window's crop when it is
        # clearly smaller than the frame (sharper + cheaper); coordinates map
        # back by the crop offset. Any failure keeps the full frame.
        from .screen import png_bytes

        work_rgb, work_w, work_h = rgb, width, height
        off_x = off_y = 0
        roi = self._roi_rect(width, height, origin_x, origin_y)
        if roi is not None:
            try:
                from PIL import Image

                crop = Image.frombytes("RGB", (width, height), rgb).crop(roi)
                work_rgb, work_w, work_h = crop.tobytes(), crop.width, crop.height
                off_x, off_y = roi[0], roi[1]
                attempts.append("roi:cropped")
            except Exception:  # noqa: BLE001 — ROI is an upgrade, never a gate
                roi = None
                attempts.append("roi:full")
        else:
            attempts.append("roi:full")
        png = png_bytes(work_rgb, work_w, work_h)

        def _finish(found: dict, method: str, extra: dict | None = None,
                    tag: str | None = None) -> dict:
            # work coords → full-frame coords, snap to a real element, ship.
            found = dict(found)
            found["x"] = int(found["x"]) + off_x
            found["y"] = int(found["y"]) + off_y
            found.update({"method": method, "target": target,
                          "width": width, "height": height,
                          "origin": [origin_x, origin_y],
                          "attempts": attempts + [f"{tag or method}:found"]})
            if extra:
                found.update(extra)
            if roi is not None:
                found["roi"] = [roi[0] + origin_x, roi[1] + origin_y,
                                roi[2] + origin_x, roi[3] + origin_y]
            return self._snap(found, origin_x, origin_y)

        # Rung 1.5 (Tier 4) — the local grounding model, when wired. Nothing
        # leaves the machine; a miss costs one attempts entry, then cloud.
        local = self._try_local(target, png, work_w, work_h)
        if isinstance(local, dict):
            return _finish(local, "local-grounding")
        attempts.append(local)

        def _pixel_rungs() -> dict | None:
            # Rung 2 — vision, normalised thousandths of the (cropped) frame size.
            prompt = (f"{_LOCATE_PROMPT.format(w=work_w, h=work_h)}"
                      f"\nThe user described: {target}")
            reply = self._require_vision()(png, prompt)
            out = parse_locate_reply(reply, work_w, work_h)   # malformed → honest raise
            if out["found"]:
                return _finish(out, "vision")
            attempts.append("vision:not-found")

            # Rung 3 — the same (cropped) frame with a labelled grid; model names a cell.
            grid_png = png_bytes(draw_grid(work_rgb, work_w, work_h), work_w, work_h)
            grid_prompt = (f"{_GRID_PROMPT.format(cols=GRID_COLS, rows=GRID_ROWS, lastcol=chr(ord('A') + GRID_COLS - 1))}"
                          f"\nThe user described: {target}")
            grid_reply = self._require_vision()(grid_png, grid_prompt)
            cell = parse_cell_reply(grid_reply)              # malformed → honest raise
            if cell["found"]:
                cx, cy = cell_center(cell["cell"], work_w, work_h)
                return _finish({"found": True, "x": cx, "y": cy, "label": target},
                               "vision-grid", {"cell": cell["cell"].upper()}, tag="grid")
            attempts.append("grid:not-found")
            return None

        # v13.26.29: both cloud rungs SHARE one 90 s budget (was: each call
        # took the raw 60..180 s provider setting — two calls guaranteed
        # the host's 120 s E_TIMEOUT on a slow network; field log
        # 2026-12-29, screen_click + double_click both died at 120000 ms).
        # Tighten-only: an outer budget still wins over this one.
        from ..providers.router import ProviderError, vision_budget
        try:
            with vision_budget(90.0):
                got = _pixel_rungs()
        except ProviderError as exc:
            # Only PROVIDER death falls through to OCR. A malformed reply
            # from a live model still fails loudly (ToolFailed propagates —
            # the pinned contract), and no-vision-at-all stays loud too.
            # v13.26.47: dead cloud providers used to abort the whole locate
            # (and burn the full budget doing it). The ladder falls through
            # to literal OCR text instead of dying with the vision chain.
            attempts.append(f"vision:unavailable ({type(exc).__name__})")
            got = None
        if got is not None:
            return got
        ocr_hit = self._try_ocr_boxes(target, png, work_w, work_h)
        if isinstance(ocr_hit, dict):
            return _finish(ocr_hit, "ocr-text")
        attempts.append(ocr_hit)
        return {"found": False, "x": 0, "y": 0, "label": "",
                "method": "vision-grid", "target": target, "width": width,
                "height": height, "origin": [origin_x, origin_y], "attempts": attempts}

    def click_target(self, target: str) -> dict:
        """Vision-locate `target`, then click its center. Fails loudly if not found."""
        found = self.locate(target)
        if not found["found"]:
            raise ToolFailed(
                f"vision could not find {found['target']!r} on the screen — "
                "nothing was clicked. Try describing it differently.")
        pointer = self._require_pointer()
        origin_x, origin_y = found.get("origin", [0, 0])
        screen_x, screen_y = int(found["x"]) + int(origin_x), int(found["y"]) + int(origin_y)
        click = pointer.click_abs(screen_x, screen_y)
        return {"clicked": True, "target": found["target"], "label": found["label"],
                "x": found["x"], "y": found["y"],
                "screen_x": screen_x, "screen_y": screen_y,
                "method": found.get("method", "vision"),
                "attempts": found.get("attempts", []),
                "screen": {"width": found["width"], "height": found["height"],
                           "origin": found.get("origin", [0, 0])},
                "source": click.get("source", "pointer")}

    def double_click_target(self, target: str) -> dict:
        """Vision-locate `target`, then double-click its center (v13.26.26).
        Two rapid presses at the same point — a real OS double-click, not two
        single clicks seconds apart. Fails loudly if not found."""
        found = self.locate(target)
        if not found["found"]:
            raise ToolFailed(
                f"vision could not find {found['target']!r} on the screen — "
                "nothing was double-clicked. Try describing it differently.")
        pointer = self._require_pointer()
        origin_x, origin_y = found.get("origin", [0, 0])
        screen_x, screen_y = int(found["x"]) + int(origin_x), int(found["y"]) + int(origin_y)
        press = getattr(pointer, "double_click_abs", None)
        if callable(press):
            click = press(screen_x, screen_y)
        else:  # a minimal backend that only knows single clicks
            pointer.click_abs(screen_x, screen_y)
            click = pointer.click_abs(screen_x, screen_y)
        return {"clicked": True, "double": True, "target": found["target"],
                "label": found["label"],
                "x": found["x"], "y": found["y"],
                "screen_x": screen_x, "screen_y": screen_y,
                "method": found.get("method", "vision"),
                "attempts": found.get("attempts", []),
                "screen": {"width": found["width"], "height": found["height"],
                           "origin": found.get("origin", [0, 0])},
                "source": click.get("source", "pointer")}

    def type_text(self, text: str, target: str | None = None) -> dict:
        """Type text into the focused control — or click `target` first, then type."""
        if not isinstance(text, str) or not text.strip():
            raise AuraError("say what to type", code=Code.E_SCHEMA_INVALID)
        if len(text) > MAX_TYPE_CHARS:
            raise AuraError(f"the text to type is over {MAX_TYPE_CHARS} characters",
                            code=Code.E_PAYLOAD_TOO_LARGE)
        clicked_first = False
        label = ""
        if target is not None and str(target).strip():
            click = self.click_target(str(target))
            clicked_first = True
            label = click["label"]
        typed = self._require_pointer().type_text(text)
        return {"typed": True, "chars": len(text), "clicked_first": clicked_first,
                "target": (str(target).strip()[:MAX_TARGET_CHARS] if target else ""),
                "label": label, "source": typed.get("source", "keyboard")}
