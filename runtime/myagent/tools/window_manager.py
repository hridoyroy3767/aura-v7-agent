"""v13.12 P0 — the central WindowManager (the user's master-fix spec, 2026-12-24).

Why this exists: `os.startfile` and the launcher's process spawn hand a URL to
the OS, and Windows keeps the resulting window BEHIND whatever the user is
looking at — the old code reported success because a *process started*, never
asking whether the user could actually SEE the window. This module is the one
place that answers that question, for every launch path.

The workflow (spec §4), bounded at every step:
  1. find   — pid first (the correct process), then a title token; AURA's own
              window is never a target (own pid + "aura" title guard),
  2. ready  — poll until the window is visible (short, bounded timeout),
  3. restore— ShowWindow(SW_RESTORE) only when THAT window is iconic,
  4. activate — SetForegroundWindow → verify with GetForegroundWindow ==
              target hwnd → one BringWindowToTop+retry → bounded re-find retry
              (the app may have created a new window),
  5. verify — the result carries the REAL foreground verdict; Windows blocking
              activation is an honest `foreground: false` + stage + note, never
              a claimed success,
  6. report — `stages` + a `report` text block (the diagnostics format from
              spec §12) come back with every attempt.

Foreground-lock rules (spec §6): no AttachThreadInput, no synthesized input,
no repeated focus stealing — a fixed small sequence, `retries` bounded
(default 2), and an honest refusal when Windows says no. SwitchToThisWindow is
used because a background process may legally call it where
SetForegroundWindow alone is refused; it is still followed by a real
GetForegroundWindow verification.

Every user32 call sits behind an injected ``api`` (the house style): unit
tests drive a fake, a machine without Windows gets a named honest result —
never a fabricated `foreground: true`.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from ..errors import ToolFailed

SW_RESTORE = 9
SW_SHOW = 5
SW_SHOWNORMAL = 1

DEFAULT_TIMEOUT = 1.5      # seconds of bounded polling for window readiness
DEFAULT_RETRIES = 2        # re-find attempts after a blocked activation


# ── the real Windows surface (built only when actually needed) ──────────────
class Win32Api:
    """Exactly the user32 calls the workflow needs — nothing more."""

    def __init__(self) -> None:
        import ctypes
        if not hasattr(ctypes, "windll"):
            raise ToolFailed("Windows APIs are not available on this machine")
        self._ctypes = ctypes
        self._user32 = ctypes.windll.user32

    def enum_windows(self) -> list[dict]:
        """All top-level windows: hwnd, pid, title, visible, iconic."""
        ctypes = self._ctypes
        from ctypes import wintypes
        user32 = self._user32
        out: list[dict] = []
        enum_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _lparam):
            try:
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                buf = ctypes.create_unicode_buffer(512)
                user32.GetWindowTextW(hwnd, buf, 512)
                out.append({
                    "hwnd": int(hwnd),
                    "pid": int(pid.value),
                    "title": buf.value or "",
                    "visible": bool(user32.IsWindowVisible(hwnd)),
                    "iconic": bool(user32.IsIconic(hwnd)),
                })
            except Exception:  # noqa: BLE001 — one broken node never stops the scan
                return True
            return True

        try:
            user32.EnumWindows(enum_type(cb), 0)
        except Exception:  # noqa: BLE001
            return out
        return out

    def get_foreground(self) -> int:
        try:
            return int(self._user32.GetForegroundWindow() or 0)
        except Exception:  # noqa: BLE001
            return 0

    def is_window(self, hwnd: int) -> bool:
        try:
            return bool(self._user32.IsWindow(hwnd))
        except Exception:  # noqa: BLE001
            return False

    def show_window(self, hwnd: int, cmd: int) -> None:
        try:
            self._user32.ShowWindow(int(hwnd), int(cmd))
        except Exception:  # noqa: BLE001 — best effort; verification decides
            pass

    def set_foreground(self, hwnd: int) -> bool:
        try:
            return bool(self._user32.SetForegroundWindow(int(hwnd)))
        except Exception:  # noqa: BLE001
            return False

    def get_window_rect(self, hwnd: int) -> tuple | None:
        r = _RECT()
        if not self.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r)):
            return None
        return (r.left, r.top, r.right, r.bottom)

    def bring_to_top(self, hwnd: int) -> bool:
        try:
            return bool(self._user32.BringWindowToTop(int(hwnd)))
        except Exception:  # noqa: BLE001
            return False

    def switch_to(self, hwnd: int) -> None:
        """Legal for a background process (unlike SetForegroundWindow alone).
        Verification still happens through GetForegroundWindow — this call is
        never trusted by itself."""
        try:
            self._user32.SwitchToThisWindow(int(hwnd), True)
        except Exception:  # noqa: BLE001
            pass


def _new_result(**base: Any) -> dict:
    """The §7 structure — every key present, real values only, never defaults
    that pretend something happened."""
    out = {
        "success": False,
        "windows_api": "unavailable",
        "process_started": None,
        "window_found": False,
        "window_visible": False,
        "window_restored": False,
        "foreground": False,
        "focused": False,
        "target_pid": None,
        "target_hwnd": None,
        "activated_title": None,
        "attempts": 0,
        "error": None,
        "note": None,
        "stages": [],
        "report": "",
    }
    out.update(base)
    return out


@dataclass
class WindowManager:
    """Find → restore → activate → VERIFY. One verdict, honestly reported."""

    api: Any = None                      # injected Win32Api-shaped backend
    own_pid: int | None = None           # windows AURA must never target
    own_title_prefix: str = "aura"       # the Tauri window's title guard
    _stage_log: list = field(default_factory=list, repr=False)

    def _require(self):
        if self.api is None:
            self.api = Win32Api()        # raises ToolFailed off-Windows
        return self.api

    # ── enumeration / identification (spec STEP 2) ─────────────────────────
    def enumerate_windows(self) -> list[dict]:
        return list(self._require().enum_windows())

    def _is_own(self, w: dict) -> bool:
        pid = self.own_pid
        if pid is not None and w.get("pid") == pid:
            return True
        title = str(w.get("title") or "").casefold()
        return bool(self.own_title_prefix) and title.startswith(self.own_title_prefix)

    def find_window(self, pid: int | None = None, token: str | None = None,
                    *, exclude_own: bool = True, require_visible: bool = True) -> dict | None:
        """The correct window: an exact pid match first (the process we just
        started), then a casefold title-token match. Never AURA's own window,
        never an untitled ghost. Returns None honestly when nothing matches."""
        try:
            windows = self.enumerate_windows()
        except ToolFailed:
            raise
        except Exception:  # noqa: BLE001
            return None
        token_cf = (token or "").strip().casefold()

        def ok(w: dict) -> bool:
            if exclude_own and self._is_own(w):
                return False
            if require_visible and not w.get("visible"):
                return False
            if not str(w.get("title") or "").strip():
                return False
            return True

        if pid:
            for w in windows:
                if w.get("pid") == pid and ok(w):
                    return w
        if token_cf:
            for w in windows:
                if ok(w) and token_cf in str(w.get("title") or "").casefold():
                    return w
        return None

    # ── the activation workflow (spec §4) ──────────────────────────────────
    def _stage(self, name: str, ok: bool, detail: str = "") -> None:
        self._stage_log.append({"stage": name, "ok": bool(ok), "detail": detail})

    def activate(self, pid: int | None = None, token: str | None = None,
                 *, timeout: float = DEFAULT_TIMEOUT, retries: int = DEFAULT_RETRIES,
                 process_started: bool | None = None) -> dict:
        """Run the full workflow and return the §7 structure. Never raises for
        a blocked activation — `foreground: false` + the stage that failed is
        the answer; raises ToolFailed only when there is no Windows API at all
        to even try (callers convert that to an honest result too)."""
        self._stage_log = []
        result = _new_result(process_started=process_started)
        try:
            api = self._require()
            result["windows_api"] = "available"
        except ToolFailed as exc:
            result["error"] = str(exc)
            result["note"] = "window activation is unavailable on this machine"
            result["stages"] = list(self._stage_log)
            result["report"] = self.format_report(result)
            return result

        attempts = 0
        max_attempts = max(1, int(retries) + 1)
        last_error = "target window not found"
        deadline = time.monotonic() + max(0.0, timeout)

        while attempts < max_attempts:
            attempts += 1
            result["attempts"] = attempts
            w = self.find_window(pid, token)
            if w is None:
                if time.monotonic() < deadline and attempts < max_attempts:
                    time.sleep(0.15)            # the window may still be appearing
                    continue
                self._stage("target_window", False,
                            "no visible titled window matched the pid/token")
                last_error = "target window not found"
                break

            hwnd, wpid, title = int(w["hwnd"]), int(w.get("pid") or 0), str(w["title"])
            result["target_pid"] = wpid or result["target_pid"]
            result["target_hwnd"] = hwnd
            result["activated_title"] = title
            result["window_found"] = True
            self._stage("target_window", True, f"pid={wpid} hwnd={hwnd} title={title[:80]!r}")

            # readiness: visible within the bounded window (STEP 3)
            while not w.get("visible") and time.monotonic() < deadline:
                time.sleep(0.15)
                w2 = self.find_window(pid, token)
                if w2 and w2.get("visible"):
                    w = w2
                    hwnd = int(w["hwnd"])
                    result["target_hwnd"] = hwnd
                    result["activated_title"] = str(w["title"])
                    break
            result["window_visible"] = bool(w.get("visible"))
            self._stage("window_visible", result["window_visible"], "")

            # restore: only THIS window, only when it is iconic (STEP 4)
            if w.get("iconic"):
                api.show_window(hwnd, SW_RESTORE)
                time.sleep(0.1)
                w3 = self.find_window(pid, token) or w
                if w3.get("hwnd") != hwnd:
                    hwnd = int(w3["hwnd"])         # the app may have re-created it
                    result["target_hwnd"] = hwnd
                result["window_restored"] = not bool(w3.get("iconic"))
                self._stage("restore", result["window_restored"], "ShowWindow(SW_RESTORE)")
            else:
                result["window_restored"] = True   # nothing to restore — it was already up
                self._stage("restore", True, "not minimized")

            # activate + verify (STEPS 5–6)
            api.switch_to(hwnd)
            api.set_foreground(hwnd)
            fg_ok = api.get_foreground() == hwnd and api.is_window(hwnd)
            if not fg_ok:
                api.bring_to_top(hwnd)
                api.set_foreground(hwnd)
                fg_ok = api.get_foreground() == hwnd and api.is_window(hwnd)
            result["foreground"] = fg_ok
            result["focused"] = fg_ok      # a verified foreground window IS the focused one
            self._stage("foreground_activation", fg_ok,
                        "SetForegroundWindow + GetForegroundWindow verify")
            self._stage("foreground_verification", fg_ok,
                        f"foreground_hwnd={api.get_foreground()} target_hwnd={hwnd}")
            if fg_ok:
                result["success"] = True
                result["error"] = None
                result["note"] = "brought to the foreground"
                break
            last_error = ("Windows blocked foreground activation "
                          "(foreground-lock) — the window is open but stayed behind")
            # STEP 7: the app may have created ANOTHER window — re-find next loop.
            pid, token = (pid, token)
            if attempts >= max_attempts:
                break
            time.sleep(0.2)

        result["attempts"] = attempts
        if not result["success"] and result["error"] is None:
            result["error"] = last_error
            result["note"] = ("the window was opened, but Windows did not allow bringing "
                              "it to the foreground — ask the user to switch to it"
                              if result["window_found"] else
                              "no matching window could be found to activate")
        result["stages"] = list(self._stage_log)
        result["report"] = self.format_report(result)
        return result

    def own_window_rect(self) -> tuple | None:
        """AURA's own visible window rect, or None when it cannot be known.

        The CUE (find/click/analyze) uses this to avoid accidentally targeting
        AURA's own application UI (spec §26) — an element whose CENTER sits
        inside this rect is AURA's, not the app the user is driving.
        """
        for w in self.enumerate_windows():
            if not self._is_own(w) or not w["visible"] or not w["title"].strip():
                continue
            rect = self._require().get_window_rect(w["hwnd"])
            if rect:
                return tuple(int(v) for v in rect)
        return None

    def diagnose(self, pid: int | None = None, token: str | None = None) -> dict:
        """Spec §12 — a pre-flight diagnostics snapshot without acting."""
        self._stage_log = []
        result = _new_result()
        try:
            api = self._require()
            result["windows_api"] = "available"
        except ToolFailed as exc:
            result["error"] = str(exc)
            result["report"] = self.format_report(result)
            return result
        w = self.find_window(pid, token)
        if w is None:
            self._stage("target_window", False, "no visible titled window matched")
            result["error"] = "target window not found"
        else:
            result["window_found"] = True
            result["target_pid"] = int(w.get("pid") or 0)
            result["target_hwnd"] = int(w["hwnd"])
            result["activated_title"] = str(w["title"])
            result["window_visible"] = bool(w.get("visible"))
            result["window_restored"] = not bool(w.get("iconic"))
            fg = api.get_foreground() == int(w["hwnd"])
            result["foreground"] = fg
            result["focused"] = fg
            self._stage("target_window", True, str(w["title"])[:80])
            self._stage("foreground_check", fg, f"foreground_hwnd={api.get_foreground()}")
            result["success"] = fg
            result["error"] = None if fg else "window found but not in the foreground"
        result["stages"] = list(self._stage_log)
        result["report"] = self.format_report(result)
        return result

    @staticmethod
    def format_report(result: dict) -> str:
        """The §12 text block, built from the REAL stage log — a failure names
        the exact stage that broke."""
        def yn(v: Any) -> str:
            return "Yes" if v else ("No" if v is False else "n/a")
        stages = {s["stage"]: s for s in result.get("stages", [])}
        def stage(name: str, ok_text: str = "Successful", bad_text: str = "Failed") -> str:
            s = stages.get(name)
            if s is None:
                return "n/a"
            return ok_text if s["ok"] else (bad_text + (f" — {s['detail']}" if s.get("detail") else ""))
        status = "SUCCESS" if result.get("success") else (
            f"FAILED — {result.get('error') or 'unknown stage'}")
        lines = [
            "WINDOW ACTIVATION DIAGNOSTICS",
            f"Windows API: {'Available' if result.get('windows_api') == 'available' else 'Unavailable'}",
            f"Target Process: {'Found' if result.get('target_pid') else 'n/a'}",
            f"Target Window: {'Found' if result.get('window_found') else 'Not found'}",
            f"Window Visible: {yn(result.get('window_visible'))}",
            f"Window Minimized: {'Yes' if stages.get('restore', {}).get('detail') == 'ShowWindow(SW_RESTORE)' else 'No'}",
            f"Restore Operation: {stage('restore')}",
            f"Foreground Activation: {stage('foreground_activation', 'Successful', 'Blocked')}",
            f"Foreground Verification: {stage('foreground_verification', 'Passed', 'Failed')}",
            f"Final Status: {status}",
        ]
        return "\n".join(lines)
