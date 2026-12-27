"""Phase 3 — window management + keyboard/mouse, behind an injected backend (ADR-011).

The decision logic lives here and is tested against a deterministic in-memory backend.
The OS calls (`pygetwindow` for windows, `pywinauto` for keys/mouse) are import-guarded and
only exist on Windows. With no backend injected every verb raises `E_TOOL_FAILED` naming what
is missing — none of them ever returns a fabricated success.

Coordinate contract, fixed once and stated in the schema:
* `click_at` / `scroll` take pixels relative to the window's outer top-left corner;
  the backend translates them to screen space *after focusing that exact window*,
  so a stray click can never land in another application.
* `move_window` takes screen pixels (a monitor left of the primary has negative x).
* Window titles are substrings of what the OS reports — the same rule `Uia` uses.
  Zero matches and *more than one* match both fail loudly; refusing to guess is the point.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..errors import ToolFailed


class InputBackend(Protocol):
    """One method per verb. The real one is `WindowsInputBackend`; tests inject fakes."""

    def focus(self, window: str) -> dict: ...
    def close(self, window: str) -> dict: ...
    def move(self, window: str, x: int, y: int, width: int, height: int) -> dict: ...
    def media(self, action: str) -> dict: ...
    def type_keys(self, window: str, keys: str) -> dict: ...
    def click_at(self, window: str, x: int, y: int) -> dict: ...
    def scroll(self, window: str, x: int, y: int, amount: int) -> dict: ...


@dataclass
class WindowsInput:
    """The action layer. Same shape as `Uia`: a backend or a loud refusal."""

    backend: InputBackend | None = None

    def _require(self) -> InputBackend:
        if self.backend is None:
            raise ToolFailed("no window/input backend installed (needs Windows: pygetwindow + pywinauto)")
        return self.backend

    def focus(self, window: str) -> dict:
        return self._require().focus(window)

    def close(self, window: str) -> dict:
        return self._require().close(window)

    def move(self, window: str, x: int, y: int, width: int, height: int) -> dict:
        return self._require().move(window, x, y, width, height)

    def media(self, action: str) -> dict:
        """Global media keys (v7.8): play/pause, next, previous, stop — no window focus."""
        return self._require().media(action)

    def type_keys(self, window: str, keys: str) -> dict:
        return self._require().type_keys(window, keys)

    def click_at(self, window: str, x: int, y: int) -> dict:
        return self._require().click_at(window, x, y)

    def scroll(self, window: str, x: int, y: int, amount: int) -> dict:
        return self._require().scroll(window, x, y, amount)


class WindowsInputBackend:
    """Real OS calls. Windows only; every import happens inside the method it needs."""

    # ── window lookup: substring, visible only, never a guess ────────────────
    def _match(self, title: str):
        import pygetwindow as gw  # type: ignore[import-not-found]

        wins = [w for w in gw.getAllWindows() if getattr(w, "visible", False) and title in (w.title or "")]
        if not wins:
            raise ToolFailed(f"no window matches {title!r}")
        if len(wins) > 1:
            raise ToolFailed(f"{len(wins)} windows match {title!r} — refusing to guess")
        return wins[0]

    def _activate(self, w) -> None:  # pragma: no cover - Windows only
        # v13.25.13: pygetwindow's activate() is a bare SetForegroundWindow,
        # which Windows' foreground lock refuses for this background sidecar
        # — keys/clicks then land in AURA's own window while the evidence
        # claims success (the field "tab close / keys do nothing" symptom).
        # Route through the central WindowManager instead (verified
        # foreground, one assisted attempt when the lock refuses) and FAIL
        # LOUDLY when the target could not be foregrounded: input sent to
        # the wrong window is worse than an honest refusal.
        from .window_manager import WindowManager
        pid = getattr(w, "processID", None)
        res = WindowManager().activate(pid=pid, token=w.title, timeout=4.0)
        if not res.get("success"):
            raise ToolFailed(
                f"could not bring {w.title!r} to the foreground "
                f"({res.get('note') or 'activation unverified'}) — refusing to send input to the wrong window")
        if pid and int(res.get("target_pid") or 0) != int(pid):
            raise ToolFailed(
                f"foreground activation landed on a different window than {w.title!r} — refusing to send input")

    # ── verbs ────────────────────────────────────────────────────────────────
    def focus(self, window: str) -> dict:  # pragma: no cover - Windows only
        w = self._match(window)
        self._activate(w)
        return {"window": w.title, "focused": True}

    def close(self, window: str) -> dict:  # pragma: no cover - Windows only
        # WM_CLOSE, the same way a user closes it: unsaved-work prompts can appear and are theirs
        w = self._match(window)
        try:
            w.close()
        except Exception as exc:
            raise ToolFailed(f"could not close {w.title!r}: {exc}") from exc
        return {"window": w.title, "closed": True}

    def move(self, window: str, x: int, y: int, width: int, height: int) -> dict:  # pragma: no cover
        w = self._match(window)
        try:
            w.moveTo(int(x), int(y))
            w.resizeTo(int(width), int(height))
        except Exception as exc:
            raise ToolFailed(f"could not move {w.title!r}: {exc}") from exc
        # read back what the window manager actually did — evidence, not intent
        return {"window": w.title, "left": int(w.left), "top": int(w.top),
                "width": int(w.width), "height": int(w.height)}

    def media(self, action: str) -> dict:  # pragma: no cover - Windows
        import ctypes
        vk = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}
        code = vk.get(action)
        if code is None:
            raise ToolFailed(f"unknown media action {action!r} — use play_pause/next/previous/stop")
        keybd_event = ctypes.windll.user32.keybd_event
        keybd_event(code, 0, 0, 0)                       # key down
        keybd_event(code, 0, 2, 0)                       # KEYEVENTF_KEYUP
        return {"action": action, "sent": True, "source": "user32.keybd_event(VK_MEDIA_*)"}

    def type_keys(self, window: str, keys: str) -> dict:  # pragma: no cover - Windows only
        from pywinauto.keyboard import send_keys

        w = self._match(window)
        self._activate(w)
        send_keys(str(keys), with_spaces=True)
        return {"window": w.title, "keys": str(keys), "sent": True, "characters": len(str(keys))}

    def click_at(self, window: str, x: int, y: int) -> dict:  # pragma: no cover - Windows only
        from pywinauto.mouse import click

        w = self._match(window)
        self._activate(w)
        click(button="left", coords=(int(w.left) + int(x), int(w.top) + int(y)))
        return {"window": w.title, "x": int(x), "y": int(y), "clicked": True}

    def scroll(self, window: str, x: int, y: int, amount: int) -> dict:  # pragma: no cover - Windows only
        from pywinauto.mouse import scroll

        if int(amount) == 0:
            raise ToolFailed("scroll amount must be non-zero")
        w = self._match(window)
        self._activate(w)
        # 120 = one notch on Windows; positive amount scrolls up, negative down
        scroll(coords=(int(w.left) + int(x), int(w.top) + int(y)), wheel_dist=int(amount) * 120)
        return {"window": w.title, "x": int(x), "y": int(y), "amount": int(amount), "scrolled": True}
