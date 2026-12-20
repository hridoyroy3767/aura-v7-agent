"""Capture Broker — the only door through which pixels enter the agent.

Three rules from the contract, all enforced here rather than by convention:

1. **Window scope, not the desktop.** A capture names a window; there is no "grab everything".
2. **A session token is required.** `capture_window` carries one in its args; the contract says
   "minted by the broker; a capture without it is refused". The broker mints it, the broker
   checks it, and a token for one session is not valid for another.
3. **Everything that comes out is untrusted.** OCR text read off a screen is `trust: untrusted`;
   the frame is labelled before anything downstream sees it.

The actual screen grab needs Windows (`mss` / `windows-capture`); this module never fakes one.
With no backend installed, `capture_window` fails loudly with `E_TOOL_FAILED` — which is the
honest answer on a machine that cannot capture.
"""
from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import dataclass, field
from typing import Protocol

from ..errors import AuraError, Code, ToolFailed

#: 32 chars is the contract's minimum length for `session_token`
TOKEN_BYTES = 24        # → 48 hex chars


@dataclass
class Frame:
    png: bytes
    dpi: int
    window_title: str
    width: int = 0
    height: int = 0

    def evidence(self) -> dict:
        return {"bytes": len(self.png), "sha256": hashlib.sha256(self.png).hexdigest(),
                "dpi": self.dpi, "width": self.width, "height": self.height,
                "window_title": self.window_title, "trust": "untrusted"}


class CaptureBackend(Protocol):
    """One method. A backend that cannot grab a specific window must raise, not substitute."""

    def grab(self, window_title: str) -> Frame: ...


class Broker:
    """Mints the session token and refuses any capture that cannot show one."""

    def __init__(self, backend: CaptureBackend | None = None, session: str | None = None):
        self.backend = backend
        self.session = session or secrets.token_hex(8)
        self._token = secrets.token_hex(TOKEN_BYTES)
        self._minted_at = time.time()

    @property
    def token(self) -> str:
        """The value `capture_window.session_token` must carry. Never logged."""
        return self._token

    def verify(self, supplied: str) -> bool:
        import hmac
        if not supplied or not isinstance(supplied, str):
            return False
        return hmac.compare_digest(self._token, supplied)

    def capture(self, window_title: str, session_token: str) -> Frame:
        if not self.verify(session_token):
            raise AuraError("capture refused: session token is not valid for this session",
                            code=Code.E_SCOPE_DENIED)
        if not window_title or not window_title.strip():
            raise AuraError("capture needs a window — the whole desktop is never in scope",
                            code=Code.E_SCOPE_DENIED)
        if self.backend is None:
            raise ToolFailed("no capture backend installed (needs Windows: mss/windows-capture)")
        frame = self.backend.grab(window_title.strip())
        if frame.width and frame.height and frame.width * frame.height > 40_000_000:
            raise ToolFailed(f"frame too large: {frame.width}x{frame.height}")
        return frame


@dataclass
class WindowsCaptureBackend:
    """mss-based grab of one window's client rect. Import-guarded: absent on Linux/CI."""

    def grab(self, window_title: str) -> Frame:
        try:
            import mss            # type: ignore
            import pygetwindow     # type: ignore
        except ImportError as exc:  # pragma: no cover - exercised only on Windows
            raise ToolFailed(f"capture backend unavailable: {exc}") from exc
        wins = [w for w in pygetwindow.getWindowsWithTitle(window_title) if w.visible]
        if not wins:                                   # pragma: no cover - Windows only
            raise ToolFailed(f"no visible window matches {window_title!r}")
        w = wins[0]
        box = {"left": max(0, w.left), "top": max(0, w.top), "width": w.width, "height": w.height}
        with mss.mss() as sct:                          # pragma: no cover - Windows only
            raw = sct.grab(box)
            png = bytes(mss.tools.to_png(raw.rgb, raw.size))  # type: ignore[attr-defined]
        import ctypes                                   # pragma: no cover - Windows only
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)     # type: ignore[attr-defined]
            dpi = ctypes.windll.user32.GetDpiForSystem()       # type: ignore[attr-defined]
        except Exception:
            dpi = 96
        return Frame(png=png, dpi=dpi, window_title=w.title,
                     width=w.width, height=w.height)
