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
* **Vision is opt-in and policy-gated.** Both verbs are R2 (CONFIRM): the pixels
  leave the machine only for the one vision call the user's own approved command
  asked for, and the click/type itself runs only after the approval card — the
  same gate as `click_at` / `type_keys`.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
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


@dataclass
class WindowsPointerBackend:
    """Real OS pointer. Windows only; every import happens inside the method."""

    def click_abs(self, x: int, y: int) -> dict:  # pragma: no cover - Windows only
        import ctypes

        u32 = ctypes.windll.user32
        u32.SetCursorPos(int(x), int(y))
        MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
        u32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        u32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        return {"x": int(x), "y": int(y), "source": "user32.SetCursorPos+mouse_event"}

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

    def locate(self, target: str) -> dict:
        """Find `target` on the current screen. Read-only — acts on nothing.

        v13.1 ladder: accessibility text first (exact, offline, private), then
        vision in thousandths, then the labelled-grid fallback. The result says
        which rung answered (`method`) and what each rung did (`attempts`)."""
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

        from .screen import png_bytes
        png = png_bytes(rgb, width, height)

        # Rung 2 — vision, normalised thousandths of the exact frame size.
        prompt = (f"{_LOCATE_PROMPT.format(w=width, h=height)}"
                  f"\nThe user described: {target}")
        reply = self._require_vision()(png, prompt)
        out = parse_locate_reply(reply, width, height)   # malformed → honest raise
        if out["found"]:
            out.update({"method": "vision", "target": target, "width": width,
                        "height": height, "origin": [origin_x, origin_y],
                        "attempts": attempts + ["vision:found"]})
            return out
        attempts.append("vision:not-found")

        # Rung 3 — the same frame with a labelled grid; the model names a cell.
        grid_png = png_bytes(draw_grid(rgb, width, height), width, height)
        grid_prompt = (f"{_GRID_PROMPT.format(cols=GRID_COLS, rows=GRID_ROWS, lastcol=chr(ord('A') + GRID_COLS - 1))}"
                       f"\nThe user described: {target}")
        grid_reply = self._require_vision()(grid_png, grid_prompt)
        cell = parse_cell_reply(grid_reply)              # malformed → honest raise
        if cell["found"]:
            cx, cy = cell_center(cell["cell"], width, height)
            return {"found": True, "x": cx, "y": cy, "label": target,
                    "method": "vision-grid", "cell": cell["cell"].upper(),
                    "target": target, "width": width, "height": height,
                    "origin": [origin_x, origin_y],
                    "attempts": attempts + ["grid:found"]}
        attempts.append("grid:not-found")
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
