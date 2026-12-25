"""P6 — the OS event observer. Opt-in, throttled, and never a keylogger.

The contract's note is blunt: "no keylogger, no hooks in code" — and that is enforced here.
This module does not install a keyboard hook and contains no call that reads keystrokes.
What it offers is a bounded, opt-in stream of *window-level* facts (which window took focus,
when the user was idle) — the minimum needed for "the user switched to Excel" style context.

Rules enforced here rather than promised elsewhere:

  * **opt-in** — `Observer(opt_in=True)` and nothing is observed otherwise; `opt_in=False`
    is the default and calling `poll()` without it raises, it does not silently return []
  * **no keystrokes** — there is no API in this module to read a key. A `KeystrokeSource`
    does not exist and an audit check fails the build if one is ever added
  * **throttled** — one poll per `min_interval_s` (default 1 s); a busy loop costs nothing
  * **history is the user's** — `history()` returns what was kept and `forget()` deletes it;
    the ring buffer is bounded so "kept" cannot become "everything forever"
"""
from __future__ import annotations

import collections
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..errors import AuraError, Code

#: window-level facts only. A key event has no member here and cannot be expressed.
EVENT_KINDS = ("focus_changed", "idle_started", "idle_ended", "window_opened", "window_closed")


@dataclass(frozen=True)
class Event:
    kind: str
    window: str = ""
    detail: str = ""

    def __post_init__(self) -> None:
        if self.kind not in EVENT_KINDS:
            raise AuraError(f"unknown event kind {self.kind!r}", code=Code.E_SCHEMA_INVALID)

    def to_dict(self) -> dict:
        return {"kind": self.kind, "window": self.window, "detail": self.detail}


def windows_foreground() -> str | None:
    """Current foreground window title via user32 — the real Windows provider.

    Headless runners (CI session 0) legitimately have no foreground window and
    return None. This never raises: an unreadable foreground is "no event", not
    a crash. Window-level titles only — no keys, no HWND reuse outside the call.
    """
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        from ..tools.window_manager import _configure_user32   # P0.1 FIX 2
        user32 = _configure_user32(ctypes.windll.user32, ctypes)  # type: ignore[attr-defined]
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        length = int(user32.GetWindowTextLengthW(hwnd))
        if length <= 0:
            return None
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value.strip()
        return title or None
    except Exception:
        return None


@dataclass
class Observer:
    """A throttled ring buffer of window-level events. No hooks, no keys."""
    opt_in: bool = False
    min_interval_s: float = 1.0
    capacity: int = 200
    #: injected: returns the current foreground window title, or None
    foreground: Callable[[], str | None] | None = None
    _last_poll: float = 0.0
    _last_window: str | None = None
    _buf: collections.deque = field(default_factory=lambda: collections.deque(maxlen=200))

    def __post_init__(self) -> None:
        self._buf = collections.deque(maxlen=self.capacity)

    def poll(self, now: float | None = None) -> list[Event]:
        """Ask for the current window. Raises if not opted in; returns [] if throttled."""
        if not self.opt_in:
            raise AuraError("event observer is not opted in", code=Code.E_SCOPE_DENIED)
        t = now if now is not None else time.monotonic()
        if t - self._last_poll < self.min_interval_s:
            return []
        self._last_poll = t
        if self.foreground is None:
            return []
        try:
            title = self.foreground()
        except Exception:
            return []                      # an unreadable foreground is not an event
        if not title or title == self._last_window:
            return []
        self._last_window = title
        ev = Event(kind="focus_changed", window=str(title)[:200])
        self._buf.append(ev)
        return [ev]

    def history(self) -> list[dict]:
        return [e.to_dict() for e in self._buf]

    def forget(self) -> int:
        """The user's right to erase. Returns how many events were dropped."""
        n = len(self._buf)
        self._buf.clear()
        return n

    def opt_out(self) -> None:
        self.opt_in = False
        self.forget()
