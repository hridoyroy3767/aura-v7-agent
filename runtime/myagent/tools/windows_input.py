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


class _Win:
    """pygetwindow-shaped view over one WindowManager enumeration row
    (v13.26.47): the verbs below read .title/.left/.top and call
    .close()/.moveTo()/.resizeTo() — all served by the central Win32 API
    (GetWindowRect / WM_CLOSE / SetWindowPos), no pygetwindow involved."""

    def __init__(self, row: dict, api):
        self._api = api
        self.title = str(row.get("title") or "")
        self.visible = bool(row.get("visible"))
        self.processID = row.get("pid")
        self.hwnd = int(row.get("hwnd") or 0)

    def _rect(self) -> tuple[int, int, int, int]:
        try:
            rect = self._api.get_window_rect(self.hwnd)
        except Exception:  # noqa: BLE001 — geometry degrades to origin, never crashes a verb
            rect = None
        return rect or (0, 0, 0, 0)

    @property
    def left(self) -> int:
        return int(self._rect()[0])

    @property
    def top(self) -> int:
        return int(self._rect()[1])

    @property
    def width(self) -> int:
        return int(self._rect()[2])

    @property
    def height(self) -> int:
        return int(self._rect()[3])

    def close(self) -> None:
        if not self._api.close_window(self.hwnd):
            raise ToolFailed(f"close refused for window {self.title!r}")

    def moveTo(self, x: int, y: int) -> None:
        self._api.set_window_pos(self.hwnd, int(x), int(y))

    def resizeTo(self, width: int, height: int) -> None:
        self._api.set_window_pos(self.hwnd, None, None, int(width), int(height))


class WindowsInputBackend:
    """Real OS calls. Windows only; every import happens inside the method it needs."""

    # ── window lookup: substring, visible only, never a guess ────────────────
    # v13.26.36 field fix (session 2026-12-30_104537): focus/scroll on
    # 'chrome' failed every time. Matching was case-SENSITIVE substring
    # ('chrome' not in '… — Google Chrome'), there was no appearance
    # wait for a just-launched window, and the refusal named nothing —
    # the caller could not correct itself. Now: casefolded match, a
    # bounded 3 s poll while a launch settles, and refusals list the
    # visible titles (bounded) so the planner can retry with the real
    # title instead of guessing blind.
    _MATCH_WAIT_S = 3.0

    @staticmethod
    def _matching(windows, title: str) -> list:
        """Rows are WindowManager enumeration dicts (v13.26.47)."""
        needle = str(title or "").casefold()
        return [w for w in windows
                if w.get("visible")
                and needle in str(w.get("title") or "").casefold()]

    @staticmethod
    def _titles(windows, limit: int = 8) -> list[str]:
        return [str(w.get("title") or "")[:60] for w in windows][:limit]

    def _match(self, title: str):
        import time

        # v13.26.47: enumerate through the central WindowManager (ctypes
        # EnumWindows) instead of pygetwindow. Field log 2027-01-02: inside
        # the frozen sidecar pygetwindow returned ZERO windows ("open
        # windows: []") while the same process's ctypes enumeration listed
        # them fine for list_windows/UIA — so scroll/focus always failed.
        from .window_manager import WindowManager

        wm = WindowManager()
        api = wm._require()      # ToolFailed off-Windows — honest refusal
        deadline = time.monotonic() + float(getattr(self, "_MATCH_WAIT_S", 3.0))
        while True:
            all_wins = wm.enumerate_windows()
            wins = self._matching(all_wins, title)
            if wins:
                break
            if time.monotonic() >= deadline:
                seen = self._titles([w for w in all_wins if w.get("visible")])
                raise ToolFailed(
                    f"no window matches {title!r} (open windows: {seen!r}) — "
                    "use the exact title from this list")
            time.sleep(0.25)
        if len(wins) > 1:
            raise ToolFailed(
                f"{len(wins)} windows match {title!r} {self._titles(wins)!r} "
                "— refusing to guess; use a fuller title")
        return _Win(wins[0], api)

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
