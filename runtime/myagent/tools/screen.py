"""v7.3 — `take_screenshot` / `record_screen`: the user's own screen, saved on their own disk.

"take a screenshot" and "record the screen" are capture requests, so the privacy rule is
simple and absolute: the pixels go to a file under AURA_HOME (screenshots/ ,
recordings/ ) and nowhere else — no upload, no cloud, no evidence channel out.

Design: pixel capture is injected (`FrameBackend.grab() -> (rgb, w, h)`); the real one
wraps mss and only runs on Windows. Without a backend the verbs fail loudly, never
simulate a capture. PNG encoding is pure stdlib (zlib), so a screenshot needs nothing
extra in the frozen runtime; the recording streams into a real mp4 (H.264) when the
pinned `imageio-ffmpeg` package is present, and falls back to a small animated GIF with
Pillow otherwise. Recordings are bounded (2–10 s) so the cost stays real
and small on every call.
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

MAX_RECORD_SECONDS = 120
GIF_MAX_SECONDS = 10
RECORD_FPS = 2
VIDEO_FPS = 8
MAX_FRAME_WIDTH = 960

# v7.4: real video files when the pinned ffmpeg-bundling package is present.
# Absent package = honest GIF fallback, never a fake video file.
try:
    import imageio_ffmpeg  # noqa: F401
    _HAS_FFMPEG = True
except Exception:
    _HAS_FFMPEG = False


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


def pick_monitor(monitors: Any, index: int | None) -> Any:
    """Choose one mss monitor dict. The mss list is [0]=the whole virtual
    screen (union of every monitor), [1]=the primary, [2..]=the rest in OS
    order. The Settings UI numbers monitors 0=primary, 1=second, … so UI
    index N maps to ``monitors[N+1]``; ``None`` keeps the legacy union grab.
    An out-of-range index falls back to the primary — never crashes, never
    grabs the wrong screen silently into a click."""
    if not monitors:
        return None
    if index is None:
        return monitors[0]
    i = int(index)
    if 0 <= i + 1 < len(monitors):
        return monitors[i + 1]
    return monitors[1] if len(monitors) > 1 else monitors[0]


class FrameBackend(Protocol):
    def grab(self) -> tuple[bytes, int, int]: ...   # rgb24 rows, width, height


class MssBackend:
    """The real Windows capture: the whole virtual screen, via mss.

    v13.1 — the grab also records `origin`, the (left, top) of the captured
    virtual screen. On a multi-monitor desk that origin is NOT (0, 0) (a second
    monitor to the left makes it negative), and a click computed in frame space
    without it lands one monitor away — the classic coordinate-drift bug."""

    origin: tuple[int, int] = (0, 0)
    #: v13.26.15 — Settings → PC control → Monitor index (executor sets it
    #: per call from the prefs store). None = legacy virtual-screen union.
    monitor_index: int | None = None

    def grab(self) -> tuple[bytes, int, int]:       # pragma: no cover - Windows only
        try:
            import mss
        except ImportError as exc:
            raise ToolFailed(f"screen capture unavailable: {exc}") from exc
        with mss.mss() as sct:
            mon = pick_monitor(sct.monitors, self.monitor_index)
            shot = sct.grab(mon)
            self.origin = (int(mon.get("left", 0)), int(mon.get("top", 0)))
            return bytes(shot.rgb), int(shot.width), int(shot.height)


@dataclass
class ScreenCapture:
    backend: Any = None          # FrameBackend-shaped; None → loud failure, never a fake
    home: pathlib.Path | None = None

    def _require(self) -> FrameBackend:
        if self.backend is None:
            raise ToolFailed("no screen-capture backend installed (needs Windows: mss)")
        return self.backend

    def _stop_marker(self) -> pathlib.Path:
        # v7.8: an early stop is a FILE the desktop host writes (its own process —
        # the runtime may be blocked inside the recorder). We poll it between frames.
        return self._folder("") / "recording.stop"

    def _stop_requested(self) -> bool:
        return self._stop_marker().exists()

    def _folder(self, name: str) -> pathlib.Path:
        base = self.home or pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura"))
        folder = base / name
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def grab_rgb(self) -> tuple[bytes, int, int]:
        """Public raw-frame grab: (rgb24 bytes, width, height).

        P0.2 FIELD BUG (runtime-5.log: "screen_click crashed AttributeError:
        'ScreenCapture' object has no attribute 'grab'"): wiring hands the
        ScreenCapture itself to VisionControl/CUE as their frame source, and
        VisionControl calls `.grab()` (the FrameBackend protocol). ScreenCapture
        only had the private `_grab_frame` (a PIL Image) — so screen_click
        crashed on the real app while mock tests (fake frames with .grab())
        passed. grab_rgb() is the protocol-shaped public surface; the PIL
        variant below stays for recording."""
        rgb, w, h = self._require().grab()
        if not rgb or w <= 0 or h <= 0:
            raise ToolFailed("capture backend returned an empty frame")
        return bytes(rgb), int(w), int(h)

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
        """Bounded screen recording under AURA_HOME/recordings.

        v7.4: with `imageio-ffmpeg` installed (pinned in requirements.lock) this
        writes a **real mp4 video file** — frames stream straight into the
        bundled ffmpeg at 8 fps, so a 2-minute capture is a file on disk, never a
        memory bomb. Without the package it degrades to the old animated GIF
        (capped at 10 s) with an honest note. Nothing is ever uploaded.
        """
        if not isinstance(seconds, int) or not 2 <= seconds <= MAX_RECORD_SECONDS:
            raise AuraError(f"record seconds {seconds!r} must be an integer in 2..{MAX_RECORD_SECONDS}",
                            code=Code.E_SCHEMA_INVALID)
        self._require()
        try:
            self._stop_marker().unlink(missing_ok=True)   # a fresh take clears an old stop
        except OSError:
            pass
        if _HAS_FFMPEG:
            return self._record_mp4(seconds)
        return self._record_gif(seconds)

    def _fit(self, img: Any) -> Any:
        if img.width > MAX_FRAME_WIDTH:
            img = img.resize((MAX_FRAME_WIDTH, max(1, round(img.height * MAX_FRAME_WIDTH / img.width))))
        return img

    def _record_mp4(self, seconds: int) -> dict:
        """Stream grabbed frames into a real H.264 mp4 (half-res, 8 fps)."""
        # imageio_ffmpeg is the module-level probe import above; the caller
        # (_record) only routes here when _HAS_FFMPEG is True.

        img0, _w, _h = self._grab_frame()
        img0 = self._fit(img0)
        size = (img0.width, img0.height)
        path = self._folder("recordings") / f"record-{datetime.now():%Y%m%d-%H%M%S}.mp4"
        writer = imageio_ffmpeg.write_frames(
            str(path), size, fps=VIDEO_FPS, codec="libx264", quality=7,
            pix_fmt_in="rgb24",
        )
        writer.send(None)  # open the pipeline
        frames = 0
        start = time.monotonic()
        stopped_early = False
        try:
            while True:
                img, _w, _h = self._grab_frame()
                img = self._fit(img)
                writer.send(img.convert("RGB").resize(size).tobytes())
                frames += 1
                if self._stop_requested():          # v7.8: the stop button
                    stopped_early = True
                    break
                remaining = seconds - (time.monotonic() - start)
                if remaining <= 0:
                    break
                time.sleep(min(1.0 / VIDEO_FPS, remaining))
        finally:
            writer.close()
            try:
                self._stop_marker().unlink(missing_ok=True)
            except OSError:
                pass
        elapsed = max(1, round(time.monotonic() - start))
        out = {"path": str(path), "frames": frames, "seconds": elapsed,
               "width": size[0], "height": size[1], "fps": VIDEO_FPS,
               "mime": "video/mp4"}
        if stopped_early:
            out["stopped_early"] = True
            out["note"] = "Stopped — everything recorded so far is saved."
        return out

    def _record_gif(self, seconds: int) -> dict:
        """No ffmpeg package → animated GIF, honestly capped at 10 s."""
        try:
            from PIL import Image  # noqa: F401
        except ImportError as exc:
            raise ToolFailed(f"screen recording needs Pillow or imageio-ffmpeg: {exc}") from exc
        capped = min(seconds, GIF_MAX_SECONDS)
        frames: list[Any] = []
        start = time.monotonic()
        deadline = start + capped
        stopped_early = False
        while True:
            img, _w, _h = self._grab_frame()
            frames.append(self._fit(img))
            if self._stop_requested():              # v7.8: the stop button
                stopped_early = True
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(1.0 / RECORD_FPS, remaining))
        path = self._folder("recordings") / f"record-{datetime.now():%Y%m%d-%H%M%S}.gif"
        frames[0].save(path, save_all=True, append_images=frames[1:],
                       duration=int(1000 / RECORD_FPS), loop=0, optimize=True)
        try:
            self._stop_marker().unlink(missing_ok=True)
        except OSError:
            pass
        note = ("" if capped == seconds else
                f"imageio-ffmpeg is not installed — a short GIF was made ({capped} s). "
                "For the full video run `pip install imageio-ffmpeg`.")
        elapsed = max(1, round(time.monotonic() - start)) if stopped_early else capped
        out = {"path": str(path), "frames": len(frames), "seconds": elapsed,
               "width": frames[0].width, "height": frames[0].height,
               "mime": "image/gif", "note": note}
        if stopped_early:
            out["stopped_early"] = True
            out["note"] = (note + " " if note else "") + "Stopped."
        return out
