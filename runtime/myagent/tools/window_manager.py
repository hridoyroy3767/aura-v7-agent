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

Foreground-lock rules (spec §6, amended v13.25.13): no synthesized input,
no repeated focus stealing — a fixed small sequence, `retries` bounded
(default 2), and an honest refusal when Windows says no. SwitchToThisWindow
comes first because a background process may legally call it where
SetForegroundWindow alone is refused. Field evidence (v13.25.12, HP laptop):
once Windows' foreground-lock timeout has expired for this long-lived
background sidecar, even SwitchToThisWindow is refused, so bounded
AttachThreadInput-assisted attempts follow a failed plain attempt
(v13.26.6: attach to BOTH the target window's thread and the current
foreground thread, tap Alt to clear the lock, then
SetForegroundWindow/BringWindowToTop, detach in `finally`, verify again;
the 2026-12-27 field evidence showed attaching only the foreground thread
was still refused). Every attempt is
still followed by real GetForegroundWindow verification — `foreground` is
only ever True when Windows itself confirms it.

Every user32 call sits behind an injected ``api`` (the house style): unit
tests drive a fake, a machine without Windows gets a named honest result —
never a fabricated `foreground: true`.
"""
from __future__ import annotations

import ctypes
import logging
import time
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Any

from ..errors import ToolFailed

# v13.26.40 WIN-01 — every activation attempt now leaves an INFO trail in
# the session log (chosen HWND/title, restore outcome, verified foreground
# HWND, final verdict). The field log for v13.26.39 showed only the tool
# wrapper's "ok" lines, so "did it actually come forward?" was unprovable
# from evidence. Stage data was always collected — it just never reached
# the log the user sends on failure.
log = logging.getLogger(__name__)

SW_RESTORE = 9
SW_SHOW = 5
SW_SHOWNORMAL = 1

DEFAULT_TIMEOUT = 1.5      # seconds of bounded polling for window readiness
DEFAULT_RETRIES = 2        # re-find attempts after a blocked activation


# ── P0.1 FIX 2: 64-bit handle safety ────────────────────────────────────────
# Without explicit argtypes/restype, ctypes assumes every call returns a
# 32-bit int — on 64-bit Windows that TRUNCATES HWNDs (pointer-sized) in
# GetForegroundWindow and corrupts every comparison against a real handle.
# `_configure_user32` pins the true signatures once, at backend construction;
# it takes the user32 handle as a parameter so unit tests can verify the
# signatures against a fake without a Windows machine.
class _RECT(ctypes.Structure):
    """Win32 RECT: four LONGs. LONG is 32-bit on Windows (LLP64), so c_int32
    is exact on every platform — a c_long would be 8 bytes off-Windows."""

    _fields_ = [("left", ctypes.c_int32), ("top", ctypes.c_int32),
                ("right", ctypes.c_int32), ("bottom", ctypes.c_int32)]


_ENUM_CB_TYPES: dict[int, Any] = {}


def _shared_enum_cb_type(ct: Any = None) -> Any:
    """THE EnumWindows callback type — created ONCE per ctypes module and
    shared by every caller in this process (window_manager, apps).

    v13.22.1 FIELD BUG (user runtime-6.log, 2026-12-25: close_window /
    focus_window / type_keys / scroll all crashed with
    "argument 1: TypeError: expected WinFunctionType instance instead of
    WinFunctionType"): each call site used to build its OWN
    WINFUNCTYPE(BOOL, HWND, LPARAM) class while `_configure_user32` pinned
    `EnumWindows.argtypes` to yet another one — and that pin lives on the
    process-global user32 function, so it also broke pygetwindow's own
    callback. Windows enforces callback-type identity where the Linux
    test rigs did not, so the sandbox stayed green while real Windows
    crashed. One shared type + NO argtypes pin (below) removes the whole
    class: callback instances carry their own full-width prototype."""
    ct = ct or ctypes
    key = id(ct)
    if key not in _ENUM_CB_TYPES:
        factory = getattr(ct, "WINFUNCTYPE", None) or ct.CFUNCTYPE
        _ENUM_CB_TYPES[key] = factory(wintypes.BOOL, wintypes.HWND,
                                      wintypes.LPARAM)
    return _ENUM_CB_TYPES[key]


def _configure_user32(user32: Any, ct: Any = None) -> Any:
    """Pin argtypes/restype for every user32 call this module makes.

    HWND/LPARAM/DWORD are pointer-safe ctypes types (never truncated on
    64-bit), GetWindowRect writes through a real _RECT*, and EnumWindows
    argtypes are deliberately NOT pinned (v13.22.1: the pin lives on the
    process-global user32 function and broke every other in-process
    caller's callback on Windows — see `_shared_enum_cb_type`). Returns
    the handle."""
    ct = ct or ctypes
    wt = wintypes
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wt.HWND
    # WINFUNCTYPE exists only on Windows (stdcall); CFUNCTYPE is the same
    # shape elsewhere (and identical on 64-bit Windows). Fallback keeps the
    # signature testable off-Windows without weakening the real pinning.
    # P0.2 FIELD BUG (runtime-5.log: "tool open_app crashed TypeError: item 1
    # in _argtypes_ has no from_param method"): the factory must be CALLED.
    # `getattr(...) or ct.CFUNCTYPE(...)` assigned the bare WINFUNCTYPE factory
    # as the argtype on Windows — every EnumWindows call then raised, launches
    # crashed, and URI activation failed instantly (open_url in 30 ms).
    # v13.22.1: NO EnumWindows.argtypes pin — see _shared_enum_cb_type.
    # The shared callback type's own prototype (BOOL return, full-width
    # HWND/LPARAM args) is what guarantees untruncated handles.
    user32.EnumWindows.restype = wt.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD
    user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
    user32.GetWindowTextW.restype = ct.c_int
    user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
    user32.GetClassNameW.restype = ct.c_int
    for _name in ("IsWindow", "IsWindowVisible", "IsIconic"):
        _fn = getattr(user32, _name)
        _fn.argtypes = [wt.HWND]
        _fn.restype = wt.BOOL
    user32.ShowWindow.argtypes = [wt.HWND, ct.c_int]
    user32.ShowWindow.restype = wt.BOOL
    # v13.17: window-state verbs read back via IsZoomed and close via
    # PostMessageW(WM_CLOSE). Guarded like GetWindowTextLengthW below: a
    # fake/older user32 without them must not break configuration.
    try:
        user32.IsZoomed.argtypes = [wt.HWND]
        user32.IsZoomed.restype = wt.BOOL
        user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        user32.PostMessageW.restype = wt.BOOL
        # v13.26.29: SendMessageTimeoutW is close_window's fallback when the
        # queue post is refused (see Win32Api.close_window).
        user32.SendMessageTimeoutW.argtypes = [
            wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT,
            ct.POINTER(ct.c_size_t)]
        user32.SendMessageTimeoutW.restype = ct.c_size_t
    except AttributeError:
        pass
    user32.SetForegroundWindow.argtypes = [wt.HWND]
    user32.SetForegroundWindow.restype = wt.BOOL
    user32.BringWindowToTop.argtypes = [wt.HWND]
    user32.BringWindowToTop.restype = wt.BOOL
    user32.SwitchToThisWindow.argtypes = [wt.HWND, wt.BOOL]
    user32.SwitchToThisWindow.restype = None          # VOID
    # v13.25.13: AttachThreadInput powers the ONE assisted foreground attempt
    # (see Win32Api.foreground_assisted). Guarded: a user32 without it must
    # not break configuration of everything else.
    try:
        user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
        user32.AttachThreadInput.restype = wt.BOOL
        user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, wt.ULONG_PTR]
        user32.keybd_event.restype = None
    except AttributeError:
        pass
    user32.GetWindowRect.argtypes = [wt.HWND, ct.POINTER(_RECT)]
    user32.GetWindowRect.restype = wt.BOOL
    try:
        user32.GetWindowTextLengthW.argtypes = [wt.HWND]
        user32.GetWindowTextLengthW.restype = ct.c_int
    except AttributeError:
        pass                       # only events.windows_foreground needs it
    return user32


def ensure_dpi_awareness() -> bool:
    """v13.17 (perception improvement): put the sidecar in ONE physical
    coordinate space. Without DPI awareness Windows scales what this process
    sees — screenshots (mss), UIA rects and SendInput coordinates disagree,
    so clicks land wrong on scaled laptop displays (125%/150%) and
    multi-monitor setups. PerMonitorV2 context (-4); falls back to the
    classic SetProcessDPIAware. Best-effort, call before any window exists;
    returns False off-Windows or when awareness was already set."""
    try:
        if not hasattr(ctypes, "windll"):
            return False
        user32 = ctypes.windll.user32
        try:
            ctx = user32.SetProcessDpiAwarenessContext
            ctx.argtypes = [ctypes.c_void_p]
            ctx.restype = ctypes.c_bool
            if ctx(ctypes.c_void_p(-4)):
                return True
        except AttributeError:
            pass
        user32.SetProcessDPIAware()
        return True
    except Exception:  # noqa: BLE001 — awareness is best-effort, never fatal
        return False


# ── the real Windows surface (built only when actually needed) ──────────────
class Win32Api:
    """Exactly the user32 calls the workflow needs — nothing more."""

    def __init__(self) -> None:
        if not hasattr(ctypes, "windll"):
            raise ToolFailed("Windows APIs are not available on this machine")
        self._ctypes = ctypes
        self._user32 = _configure_user32(ctypes.windll.user32, ctypes)
        self.last_close_error = 0     # v13.26.29: Win32 error of the last refused PostMessageW
        # the EnumWindows callback type is part of the signature fix: the
        # callback receives a full (64-bit) HWND + LPARAM, never truncation.
        self._enum_cb_type = _shared_enum_cb_type(ctypes)

    def enum_windows(self) -> list[dict]:
        """All top-level windows: hwnd, pid, title, class, visible, iconic.

        P0.1: every value comes back through the pinned signatures, so
        `hwnd` is the FULL handle (int of a c_void_p) and `class` (e.g.
        Chrome_WidgetWin_1 / CabinetWClass) lets the matcher demand the
        right KIND of window instead of trusting a title substring."""
        user32 = self._user32
        ct = self._ctypes
        out: list[dict] = []

        def cb(hwnd, _lparam):
            try:
                handle = wintypes.HWND(int(hwnd))
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(handle, ct.byref(pid))
                buf = ct.create_unicode_buffer(512)
                user32.GetWindowTextW(handle, buf, 512)
                cbuf = ct.create_unicode_buffer(256)
                user32.GetClassNameW(handle, cbuf, 256)
                out.append({
                    "hwnd": int(handle),
                    "pid": int(pid.value),
                    "title": buf.value or "",
                    "class": cbuf.value or "",
                    "visible": bool(user32.IsWindowVisible(handle)),
                    "iconic": bool(user32.IsIconic(handle)),
                })
            except Exception:  # noqa: BLE001 — one broken node never stops the scan
                return True
            return True

        try:
            user32.EnumWindows(self._enum_cb_type(cb), 0)
        except Exception:  # noqa: BLE001
            return out
        return out

    def get_foreground(self) -> int:
        try:                        # full 64-bit HWND (restype pinned in _configure_user32)
            return int(self._user32.GetForegroundWindow() or 0)
        except Exception:  # noqa: BLE001
            return 0

    def is_window(self, hwnd: int) -> bool:
        try:
            return bool(self._user32.IsWindow(wintypes.HWND(int(hwnd))))
        except Exception:  # noqa: BLE001
            return False

    def show_window(self, hwnd: int, cmd: int) -> None:
        try:
            self._user32.ShowWindow(wintypes.HWND(int(hwnd)), int(cmd))
        except Exception:  # noqa: BLE001 — best effort; verification decides
            pass

    def window_state(self, hwnd: int) -> str:
        """v13.17: "minimized" | "maximized" | "normal" | "unknown" — read
        back from Windows itself (IsIconic/IsZoomed), never assumed."""
        try:
            h = wintypes.HWND(int(hwnd))
            if bool(self._user32.IsIconic(h)):
                return "minimized"
            if bool(self._user32.IsZoomed(h)):
                return "maximized"
            return "normal"
        except Exception:  # noqa: BLE001
            return "unknown"

    def close_window(self, hwnd: int) -> bool:
        """v13.17: ask the window to close (WM_CLOSE). Apps with unsaved
        work may answer with a dialog instead — the caller verifies with
        is_window and fails honestly if the window survives.

        v13.26.29: PostMessageW can be refused outright (field log
        2026-12-29: `current window` close failed in 80 ms — the HWND was
        a transient/overlay handle the queue rejected). The Win32 error
        is kept on `last_close_error` (5 = access denied/UIPI, 1400 =
        invalid handle) so the caller can say WHY, and one
        SendMessageTimeout attempt follows before giving up."""
        self.last_close_error = 0
        h = wintypes.HWND(int(hwnd))
        try:
            if self._user32.PostMessageW(h, 0x0010, None, None):
                return True
            try:
                self.last_close_error = int(self._ctypes.get_last_error() or 0)
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            return False
        try:
            result = self._ctypes.c_size_t(0)
            # SMTO_ABORTIFHUNG (0x0002): never hang on an unresponsive app.
            sent = self._user32.SendMessageTimeoutW(
                h, 0x0010, None, None, 0x0002, 1500, self._ctypes.byref(result))
            return bool(sent)
        except Exception:  # noqa: BLE001
            return False

    def set_window_pos(self, hwnd: int, x=None, y=None, width=None, height=None) -> None:
        """Move/resize one window (v13.26.47 — windows_input's move verb
        rides this instead of pygetwindow, whose enumeration returned []
        inside the frozen sidecar on HP). None components stay unchanged."""
        flags = 0x0004                      # SWP_NOZORDER
        if x is None or y is None:
            flags |= 0x0002                 # SWP_NOMOVE
            x, y = int(x or 0), int(y or 0)
        if width is None or height is None:
            flags |= 0x0001                 # SWP_NOSIZE
            width, height = int(width or 0), int(height or 0)
        self._user32.SetWindowPos(wintypes.HWND(int(hwnd)), None,
                                  int(x), int(y), int(width), int(height), flags)

    def set_foreground(self, hwnd: int) -> bool:
        try:
            return bool(self._user32.SetForegroundWindow(wintypes.HWND(int(hwnd))))
        except Exception:  # noqa: BLE001
            return False

    def get_window_rect(self, hwnd: int) -> tuple | None:
        """(left, top, right, bottom) for `hwnd`, or None when Windows
        refuses / the handle is gone. P0.1 FIX 4: this used `self.user32`
        (never set), an undefined `_RECT`, and unimported `ctypes`/
        `wintypes` names — it raised NameError on EVERY call. It now goes
        through the initialized backend (`self._user32`, signatures pinned)
        and degrades to None instead of raising."""
        try:
            rect = _RECT()
            if not self._user32.GetWindowRect(wintypes.HWND(int(hwnd)),
                                              self._ctypes.byref(rect)):
                return None
            return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        except Exception:  # noqa: BLE001 — an unreadable rect is None, never a crash
            return None

    def bring_to_top(self, hwnd: int) -> bool:
        try:
            return bool(self._user32.BringWindowToTop(wintypes.HWND(int(hwnd))))
        except Exception:  # noqa: BLE001
            return False

    def switch_to(self, hwnd: int) -> None:
        """Legal for a background process (unlike SetForegroundWindow alone).
        Verification still happens through GetForegroundWindow — this call is
        never trusted by itself."""
        try:
            self._user32.SwitchToThisWindow(wintypes.HWND(int(hwnd)), True)
        except Exception:  # noqa: BLE001
            pass

    def foreground_assisted(self, hwnd: int) -> bool:
        """v13.26.6 assisted attempt — delegating to _assisted_foreground."""
        return _assisted_foreground(self, hwnd)


def _assisted_foreground(api, hwnd: int) -> bool:
    """v13.26.6 — ONE AttachThreadInput-assisted foreground attempt done
    the classic way (module-level so tests drive the REAL recipe against
    a fake lock-model backend; Win32Api.foreground_assisted delegates here)
    the way Windows actually permits it (the classic recipe used by
    Chromium's desktop window code):

    this sidecar is a long-lived BACKGROUND process, so once the
    foreground-lock timeout expires SetForegroundWindow is refused
    outright — and the v13.25.13 attempt, which attached ONLY to the
    current foreground window's thread, was ALSO refused on the field
    HP laptop (2026-12-27: `open_folder ok` ×3, Explorer stayed behind
    the chat). The recipe that lifts the lock:

      1. attach this thread to the TARGET window's thread AND to the
         current foreground window's thread (the input queues merge —
         that merge is what makes the foreground call legal),
      2. tap Alt (keybd_event down+up): Windows clears the foreground
         lock for a process whose thread has "input" from a foreground
         thread — the well-known side effect,
      3. SetForegroundWindow + BringWindowToTop while attached,
      4. detach everything in `finally`; the caller still verifies with
         GetForegroundWindow afterwards.

    Returns False (never raises) whenever a thread cannot be determined
    or attached — assistance is best-effort, verification decides."""
    try:
        user32 = api._user32
        cur_tid = api._ctypes.windll.kernel32.GetCurrentThreadId()
        attached: list[int] = []
        try:
            fg = api.get_foreground()
            tids = []
            if fg:
                fg_tid = user32.GetWindowThreadProcessId(
                    wintypes.HWND(int(fg)), None)
                if fg_tid and fg_tid != cur_tid and fg_tid not in tids:
                    tids.append(fg_tid)
            tgt_tid = user32.GetWindowThreadProcessId(
                wintypes.HWND(int(hwnd)), None)
            if tgt_tid and tgt_tid != cur_tid and tgt_tid not in tids:
                tids.append(tgt_tid)
            for tid in tids:
                if user32.AttachThreadInput(cur_tid, tid, True):
                    attached.append(tid)
            if not attached:
                return False
            # tap Alt while attached — clears the foreground lock
            try:
                user32.keybd_event(0x12, 0, 0, 0)          # VK_MENU down
                user32.keybd_event(0x12, 0, 2, 0)          # KEYEVENTF_KEYUP
            except Exception:  # noqa: BLE001 — the tap is an aid, not the act
                pass
            ok = bool(api.set_foreground(hwnd))
            if not ok:
                ok = api.bring_to_top(hwnd) or api.set_foreground(hwnd)
            return ok
        finally:
            for tid in attached:
                try:
                    user32.AttachThreadInput(cur_tid, tid, False)
                except Exception:  # noqa: BLE001 — detach best-effort
                    pass
    except Exception:  # noqa: BLE001 — assistance is best-effort; verification decides
        return False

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
        "stage_status": "unverified",
        "report": "",
    }
    out.update(base)
    return out


def window_stage_status(act: Any) -> tuple[str, dict]:
    """v13.26.47 (audit W-01): collapse an activation verdict into the five
    honest stages + ONE status string, NEVER a bare success:
    detected → visible → restored → foregrounded → verified. `status` names
    the fist stage that did NOT complete ("launched-not-detected",
    "detected-not-visible", "visible-not-restored",
    "restored-not-foregrounded"), or "foreground-verified" when every
    stage passed. A missing verdict is "unverified" with all stages False.
    """
    stages = {"detected": False, "visible": False, "restored": False,
              "foregrounded": False, "verified": False}
    if not isinstance(act, dict):
        return "unverified", stages
    stages = {
        "detected": bool(act.get("window_found")),
        "visible": bool(act.get("window_visible")),
        "restored": bool(act.get("window_restored")),
        "foregrounded": bool(act.get("foreground")),
        "verified": bool(act.get("success")),
    }
    if stages["verified"]:
        status = "foreground-verified"
    elif not stages["detected"]:
        status = "launched-not-detected"
    elif not stages["visible"]:
        status = "detected-not-visible"
    elif not stages["restored"]:
        status = "visible-not-restored"
    else:
        status = "restored-not-foregrounded"
    return status, stages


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
                    *, exclude_own: bool = True, require_visible: bool = True,
                    prefer_classes: tuple | list | None = None,
                    title_suffixes: tuple | list | None = None,
                    new_hwnds: set | None = None) -> dict | None:
        """The correct window, in strict identity order:

        1. **exact pid** (the process just started) — always wins;
        2. **title-token candidates, ranked** (P0.1 FIX 3): a window that
           APPEARED during this launch beats every pre-existing one; when
           `prefer_classes` is given only windows of those classes are even
           eligible (a browser hint never matches Notepad titled "youtube");
           inside that, a title ENDING in a known browser suffix
           ("- Google Chrome", "— Mozilla Firefox") beats a bare substring,
           and title specificity (exact > prefix > whole-word > substring)
           breaks the rest; ties keep z-order (EnumWindows order).

        Never AURA's own window, never an untitled ghost. Returns None
        honestly when nothing qualifies — a substring lookalike is NOT a
        match when hints were supplied."""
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
        classes = {str(c) for c in (prefer_classes or ())}
        suffixes = tuple(str(s).casefold() for s in (title_suffixes or ()) if s)
        fresh = {int(h) for h in (new_hwnds or ())}
        if not token_cf:
            # v13.25.7 — class-only mode (activation fallback): with NO title
            # token but explicit window classes, the identity IS the class
            # (a Chrome_WidgetWin_1 window can only be a Chromium browser).
            # Right-suffix + appeared-during-this-launch rank; z-order breaks
            # ties. Without classes an empty token still matches nothing.
            if not classes:
                return None
            cands = [w for w in windows
                     if ok(w) and str(w.get("class") or "") in classes]
            if not cands:
                return None
            def class_score(w: dict) -> int:
                title_cf = str(w.get("title") or "").casefold()
                pts = 0
                if suffixes and title_cf.endswith(suffixes):
                    pts += 25
                if fresh and int(w.get("hwnd") or 0) in fresh:
                    pts += 100
                return pts
            return max(cands, key=class_score)

        def score(w: dict) -> int:
            title_cf = str(w.get("title") or "").casefold()
            pts = 4                                   # candidate: substring hit
            if title_cf == token_cf:
                pts += 20
            elif title_cf.startswith(token_cf):
                pts += 12
            elif f" {token_cf} " in f" {title_cf} " or f" {token_cf} -" in title_cf \
                    or f"- {token_cf}" in title_cf:
                pts += 8                              # whole-word hit
            if suffixes and title_cf.endswith(suffixes):
                pts += 25                             # right browser's own suffix
            if classes and str(w.get("class") or "") in classes:
                pts += 40
            if fresh and int(w.get("hwnd") or 0) in fresh:
                pts += 100                            # appeared during THIS launch
            return pts

        cands = [w for w in windows
                 if ok(w) and token_cf in str(w.get("title") or "").casefold()]
        if classes:
            # hard filter: hints say "only windows of this kind" — an
            # unrelated lookalike is refused, never merely outranked.
            cands = [w for w in cands if str(w.get("class") or "") in classes]
        if not cands:
            return None
        return max(cands, key=score)      # first max wins → z-order on ties

    # ── the activation workflow (spec §4) ──────────────────────────────────
    def _stage(self, name: str, ok: bool, detail: str = "") -> None:
        self._stage_log.append({"stage": name, "ok": bool(ok), "detail": detail})

    def activate(self, pid: int | None = None, token: str | None = None,
                 *, timeout: float = DEFAULT_TIMEOUT, retries: int = DEFAULT_RETRIES,
                 process_started: bool | None = None,
                 prefer_classes: tuple | list | None = None,
                 title_suffixes: tuple | list | None = None,
                 new_hwnds: set | None = None) -> dict:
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
            result["stage_status"] = window_stage_status(result)[0]
            result["report"] = self.format_report(result)
            return result

        attempts = 0          # activation tries once a window is FOUND (retries-bounded)
        polls = 0             # find iterations while waiting for the window to appear
        max_attempts = max(1, int(retries) + 1)
        last_error = "target window not found"
        deadline = time.monotonic() + max(0.0, timeout)

        while True:
            polls += 1
            w = self.find_window(pid, token, prefer_classes=prefer_classes,
                                 title_suffixes=title_suffixes, new_hwnds=new_hwnds)
            if w is None:
                # v13.26.47: poll until the DEADLINE, not until the retry
                # count runs out. Field log 2027-01-02: open_app passes an
                # 8s budget, but retries=2 capped the wait at ~0.3s — a cold
                # Chrome never got the chance to appear ("target window not
                # found" while the browser was still starting).
                if time.monotonic() < deadline:
                    time.sleep(0.2)            # the window may still be appearing
                    continue
                self._stage("target_window", False,
                            "no visible titled window matched the pid/token")
                log.info("window activate: no matching window (attempt=%s pid=%s token=%r)",
                         polls, pid, token)
                result["attempts"] = polls
                last_error = "target window not found"
                break
            attempts += 1
            result["attempts"] = attempts

            hwnd, wpid, title = int(w["hwnd"]), int(w.get("pid") or 0), str(w["title"])
            result["target_pid"] = wpid or result["target_pid"]
            result["target_hwnd"] = hwnd
            result["activated_title"] = title
            result["window_found"] = True
            self._stage("target_window", True, f"pid={wpid} hwnd={hwnd} title={title[:80]!r}")
            log.info("window activate: attempt=%s target hwnd=%s pid=%s title=%r visible=%s iconic=%s",
                     attempts, hwnd, wpid, title[:80], bool(w.get("visible")), bool(w.get("iconic")))

            # readiness: visible within the bounded window (STEP 3)
            while not w.get("visible") and time.monotonic() < deadline:
                time.sleep(0.15)
                w2 = self.find_window(pid, token, prefer_classes=prefer_classes,
                                 title_suffixes=title_suffixes, new_hwnds=new_hwnds)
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
                w3 = self.find_window(pid, token, prefer_classes=prefer_classes,
                                 title_suffixes=title_suffixes, new_hwnds=new_hwnds) or w
                if w3.get("hwnd") != hwnd:
                    hwnd = int(w3["hwnd"])         # the app may have re-created it
                    result["target_hwnd"] = hwnd
                result["window_restored"] = not bool(w3.get("iconic"))
                self._stage("restore", result["window_restored"], "ShowWindow(SW_RESTORE)")
                log.info("window activate: restore hwnd=%s restored=%s", hwnd, result["window_restored"])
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
            if not fg_ok:
                # v13.25.13: the plain sequence was refused (foreground lock
                # on this background process) — ONE bounded assisted attempt,
                # then the same real verification. Backends without the
                # assisted call (test fakes) simply skip it.
                assisted = getattr(api, "foreground_assisted", None)
                if assisted is not None:
                    assisted_ok = False
                    for _a_try in range(3):
                        try:
                            assisted_ok = bool(assisted(hwnd))
                        except Exception:  # noqa: BLE001 — assistance never breaks activation
                            assisted_ok = False
                        self._stage("foreground_activation_assisted", assisted_ok,
                                    "AttachThreadInput-assisted SetForegroundWindow")
                        fg_ok = api.get_foreground() == hwnd and api.is_window(hwnd)
                        if fg_ok:
                            break
                        # retry only while the attempt is doing something:
                        # the foreground window actually changed, or the
                        # call itself reported success (the lock may need a
                        # moment). A hard refusal repeats identically —
                        # stop instead of stealing focus three times.
                        now_fg = api.get_foreground()
                        if now_fg == hwnd:
                            fg_ok = api.is_window(hwnd)
                            break
                        if not assisted_ok and _a_try > 0:
                            break
            result["foreground"] = fg_ok
            result["focused"] = fg_ok      # a verified foreground window IS the focused one
            self._stage("foreground_activation", fg_ok,
                        "SetForegroundWindow + GetForegroundWindow verify")
            self._stage("foreground_verification", fg_ok,
                        f"foreground_hwnd={api.get_foreground()} target_hwnd={hwnd}")
            log.info("window activate: foreground=%s target_hwnd=%s foreground_hwnd=%s title=%r",
                     fg_ok, hwnd, api.get_foreground(), title[:80])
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
        result["stage_status"] = window_stage_status(result)[0]
        result["report"] = self.format_report(result)
        log.info("window activate done: success=%s foreground=%s target_hwnd=%s attempts=%s error=%r",
                 result["success"], result["foreground"], result["target_hwnd"],
                 attempts, result["error"])
        return result

    def own_window_rect(self) -> tuple | None:
        """AURA's own visible window rect, or None when it cannot be known.

        The CUE (find/click/analyze) uses this to avoid accidentally targeting
        AURA's own application UI (spec §26) — an element whose CENTER sits
        inside this rect is AURA's, not the app the user is driving.

        P0.1 FIX 4: unknowable means None, ALWAYS — no Windows API (off-
        Windows), an enumeration failure, or a refused GetWindowRect all
        degrade to None (the CUE then excludes nothing, the honest fallback)
        instead of propagating an exception into screen reads."""
        try:
            windows = self.enumerate_windows()
            api = self._require()
        except Exception:  # noqa: BLE001 — unknown own rect excludes nothing
            return None
        for w in windows:
            if not self._is_own(w) or not w.get("visible") \
                    or not str(w.get("title") or "").strip():
                continue
            try:
                rect = api.get_window_rect(w["hwnd"])
            except Exception:  # noqa: BLE001
                return None
            if rect:
                return tuple(int(v) for v in rect)
        return None

    def diagnose(self, pid: int | None = None, token: str | None = None,
                 *, prefer_classes: tuple | list | None = None,
                 title_suffixes: tuple | list | None = None,
                 new_hwnds: set | None = None) -> dict:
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
        w = self.find_window(pid, token, prefer_classes=prefer_classes,
                             title_suffixes=title_suffixes, new_hwnds=new_hwnds)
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
