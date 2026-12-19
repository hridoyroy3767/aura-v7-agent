"""v7.3 — `take_screenshot` / `record_screen`: the user's own screen, saved on their own disk.

"স্ক্রিনশট নাও" and "স্ক্রিন রেকর্ড কর" are capture requests, so the privacy rule is
simple and absolute: the pixels go to a file under AURA_HOME (screenshots/ ,
recordings/ ) and nowhere else — no upload, no cloud, no evidence channel out.

Design: pixel capture is injected (`FrameBackend.grab() -> (rgb, w, h)`); the real one
wraps mss and only runs on Windows. Without a backend the verbs fail loudly, never
simulate a capture. PNG encoding is pure stdlib (zlib), so a screenshot needs nothing
extra in the frozen runtime; the recording is assembled into a small animated GIF with
Pillow and a missing Pillow is reported, never faked. Recordings are bounded (2–10 s at
2 fps) so the approval card states a real, small cost.
"""
from __future__ import annotations

import os
import pathlib
import struct
import time
import zlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from ..errors import AuraError, Code, ToolFailed

MAX_RECORD_SECONDS = 10
RECORD_FPS = 2
MAX_FRAME_WIDTH = 960


def png_bytes(rgb: bytes, w: int, h: int) -> bytes:
    """A minimal RGB PNG encoder — no Pillow needed for a still shot."""
    stride = w * 3
    raw = b"".join(b"\x00" + rgb[y * stride:(y + 1) * stride] for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


class FrameBackend(Protocol):
    def grab(self) -> tuple[bytes, int, int]: ...   # rgb24 rows, width, height


class MssBackend:
    """The real Windows capture: the whole virtual screen, via mss."""

    def grab(self) -> tuple[bytes, int, int]:       # pragma: no cover - Windows only
        try:
            import mss
        except ImportError as exc:
            raise ToolFailed(f"screen capture unavailable: {exc}") from exc
        with mss.mss() as sct:
            shot = sct.grab(sct.monitors[0])
            return bytes(shot.rgb), int(shot.width), int(shot.height)


@dataclass
class ScreenCapture:
    backend: Any = None          # FrameBackend-shaped; None → loud failure, never a fake
    home: pathlib.Path | None = None

    def _require(self) -> FrameBackend:
        if self.backend is None:
            raise ToolFailed("no screen-capture backend installed (needs Windows: mss)")
        return self.backend

    def _folder(self, name: str) -> pathlib.Path:
        base = self.home or pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura"))
        folder = base / name
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _grab_frame(self) -> tuple[Any, int, int]:
        backend = self._require()
        rgb, w, h = backend.grab()
        if not rgb or w <= 0 or h <= 0:
            raise ToolFailed("capture backend returned an empty frame")
        from PIL import Image           # Pillow is a pinned dependency; import is lazy
        return Image.frombytes("RGB", (w, h), rgb), w, h

    def take_screenshot(self) -> dict:
        """Still shot → PNG under AURA_HOME/screenshots. Pillow only for the resize-free
        path is not needed: the stdlib encoder writes the file."""
        backend = self._require()
        rgb, w, h = backend.grab()
        if not rgb or w <= 0 or h <= 0:
            raise ToolFailed("capture backend returned an empty frame")
        data = png_bytes(rgb, w, h)
        path = self._folder("screenshots") / f"shot-{datetime.now():%Y%m%d-%H%M%S}.png"
        path.write_bytes(data)
        return {"path": str(path), "width": w, "height": h, "bytes": len(data)}

    def record_screen(self, seconds: int) -> dict:
        """Short bounded recording → animated GIF under AURA_HOME/recordings."""
        if not isinstance(seconds, int) or not 2 <= seconds <= MAX_RECORD_SECONDS:
            raise AuraError(f"record seconds {seconds!r} must be an integer in 2..{MAX_RECORD_SECONDS}",
                            code=Code.E_SCHEMA_INVALID)
        try:
            from PIL import Image
        except ImportError as exc:
            raise ToolFailed(f"screen recording needs Pillow: {exc}") from exc
        self._require()
        frames: list[Any] = []
        deadline = time.monotonic() + seconds
        while True:
            img, _w, _h = self._grab_frame()
            if img.width > MAX_FRAME_WIDTH:
                img = img.resize((MAX_FRAME_WIDTH, max(1, round(img.height * MAX_FRAME_WIDTH / img.width))))
            frames.append(img)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(1.0 / RECORD_FPS, remaining))
        path = self._folder("recordings") / f"record-{datetime.now():%Y%m%d-%H%M%S}.gif"
        frames[0].save(path, save_all=True, append_images=frames[1:],
                       duration=int(1000 / RECORD_FPS), loop=0, optimize=True)
        return {"path": str(path), "frames": len(frames), "seconds": seconds,
                "width": frames[0].width, "height": frames[0].height}
