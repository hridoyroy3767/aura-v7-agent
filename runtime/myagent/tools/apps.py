"""App allow-list + the v7.1 launcher: `open_app` really launches, or says why it cannot.

`open_app` takes a key, never a command line. The allow-list is the only vocabulary; a
machine without the app fails with the candidate paths it checked instead of pretending.
The OS calls live behind an injected backend (ADR-011): `WindowsLauncher` starts the
resolved path with `subprocess.Popen([path], shell=False)` — no shell, no arguments, no
user-controlled string ever reaches the command line — then looks for a visible window
belonging to that pid so the evidence carries a real `pid` and `window_title`. The one
addition in v7.9.2 is `--profile-directory=` (or Firefox `-P`) for a named browser
profile: the flag list is prepared and validated up front, still never a shell string.

`start_uri` is the shared shell door: `open_windows_settings` walks it with
`ms-settings:` URIs and `open_url` walks it with http(s) links. The prefix allow-list
lives here — anything else (file:, javascript:, a UNC path) never reaches ShellExecute.
"""
from __future__ import annotations

from dataclasses import dataclass
import pathlib
import re
from typing import Protocol
from urllib.parse import urlparse

from ..errors import AuraError, Code, ToolFailed
from .window_manager import WindowManager

# System-wide locations first so both Program Files layouts work, then the per-user
# install locations through environment variables (`%LOCALAPPDATA%`) — never a
# hardcoded user name. Per-user Chrome/Firefox installs are common, and an exe the
# launcher cannot find is exactly how "PC control is not working" feels.
ALLOW: dict[str, dict] = {
    "notepad": {"path": r"C:\Windows\System32\notepad.exe", "title": "Notepad"},
    "explorer": {"path": r"C:\Windows\explorer.exe", "title": "File Explorer"},
    "calc": {"path": r"C:\Windows\System32\calc.exe", "title": "Calculator"},
    "mspaint": {"path": r"C:\Windows\System32\mspaint.exe", "title": "Paint"},
    "winword": {"path": r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
                "title": "Word"},
    "powerpnt": {"path": r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE",
                 "title": "PowerPoint",
                 "candidates": [r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE",
                                r"C:\Program Files (x86)\Microsoft Office\root\Office16\POWERPNT.EXE"]},
    "excel": {"path": r"C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE",
              "title": "Excel"},
    "chrome": {"path": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
               "title": "Chrome",
               "candidates": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                              r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"]},
    "edge": {"path": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
             "title": "Edge",
             "candidates": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                            r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"]},
    "firefox": {"path": r"C:\Program Files\Mozilla Firefox\firefox.exe", "title": "Firefox",
                "candidates": [r"C:\Program Files\Mozilla Firefox\firefox.exe",
                               r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
                               r"%LOCALAPPDATA%\Mozilla Firefox\firefox.exe"]},
    "settings": {"path": r"C:\Windows\ImmersiveControlPanel\SystemSettings.exe",
                 "title": "Settings"},
    "taskmgr": {"path": r"C:\Windows\System32\Taskmgr.exe", "title": "Task Manager"},
}


# ── v9 (reference port): dynamic discovery for anything else that is installed ──
_DISCOVERY_CACHE: dict = {"t": 0.0, "apps": []}
_DISCOVERY_TTL_S = 300.0


def _norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9\u0980-\u09ff]+", " ", (s or "").lower()).strip()


def discover_apps() -> list[dict]:
    """Installed applications from the Start Menu and the App Paths registry
    (the reference `app.discover`, minus shell-namespace entries). Windows only;
    anywhere else this is simply empty and the static allow-list stands alone.

    Security stays intact: this resolves a NAME the user asked for to a real exe
    path — the user's text never becomes a path, and launches still run with no
    arguments and no shell."""
    import os
    import time as _t
    if _t.time() - _DISCOVERY_CACHE["t"] < _DISCOVERY_TTL_S and _DISCOVERY_CACHE["apps"]:
        return _DISCOVERY_CACHE["apps"]
    import pathlib
    apps: list[dict] = []
    try:
        roots = [pathlib.Path(os.environ.get("ProgramData", "C:/ProgramData"))
                 / "Microsoft/Windows/Start Menu/Programs",
                 pathlib.Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"]
        for root in roots:
            if root.is_dir():
                for lnk in root.rglob("*.lnk"):
                    apps.append({"name": lnk.stem, "target": str(lnk), "kind": "shortcut"})
        import winreg
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        name = winreg.EnumKey(k, i)
                        try:
                            with winreg.OpenKey(k, name) as sk:
                                apps.append({"name": pathlib.Path(name).stem,
                                             "target": winreg.QueryValueEx(sk, "")[0].strip('"'),
                                             "kind": "exe"})
                        except OSError:
                            pass
            except OSError:
                pass
    except Exception:                      # discovery must never break the allow-list path
        apps = []
    _DISCOVERY_CACHE.update(t=_t.time(), apps=apps)
    return apps


def _resolve_shortcut(path: str) -> str | None:
    """A .lnk is resolved to its real exe target so the launcher still gets a pid."""
    import os
    if not path.lower().endswith(".lnk"):
        return path
    try:
        import win32com.client
        shell = win32com.client.Dispatch("WScript.Shell")
        target = str(shell.CreateShortCut(path).TargetPath or "")
        return target or None
    except Exception:
        return os.path.expandvars(path) if os.path.exists(path) else None


def discover_match(exe_id: str) -> dict | None:
    """Rank installed apps against the asked name (the reference `_rank`, trimmed):
    exact normalized match first, then substring — one honest winner or None."""
    want = _norm_name(exe_id)
    if not want:
        return None
    hits = []
    for app in discover_apps():
        name = _norm_name(app["name"])
        if not name:
            continue
        if name == want:
            hits.append((0, app))
        elif want in name or name in want:
            hits.append((1, app))
    if not hits:
        return None
    hits.sort(key=lambda t: (t[0], len(t[1]["name"])))
    best = hits[0][1]
    target = _resolve_shortcut(best["target"])
    if not target:
        return None
    return {"path": target, "title": best["name"], "candidates": [target],
            "discovered": best["kind"]}


def resolve_app(exe_id: str) -> dict:
    spec = ALLOW.get(exe_id.lower())
    if spec is not None:
        return spec
    found = discover_match(exe_id)
    if found is not None:
        return found
    raise AuraError(f"app {exe_id!r} is not installed here (checked the allow-list and "
                    f"installed programs) — available: {', '.join(sorted(ALLOW))}",
                    code=Code.E_SCOPE_DENIED)


def candidates(spec: dict) -> list[str]:
    """Candidate paths with environment variables resolved (`%LOCALAPPDATA%` → the
    real folder) — an unexpanded token can never exist, so it must resolve first."""
    import os
    import re

    def expand(raw: str) -> str:
        out = os.path.expandvars(raw)                       # $VAR / ${VAR}
        out = re.sub(r"%([^%]+)%",                          # %VAR% (Windows style)
                     lambda m: os.environ.get(m.group(1), m.group(0)), out)
        return out

    return [expand(raw) for raw in (spec.get("candidates") or [spec["path"]])]


#: browsers whose "profile" the user sees by name ("Hridoy Roy") and how to launch it
PROFILE_ARG = {"chrome": "--profile-directory=", "edge": "--profile-directory=", "firefox": "-P"}


def profile_user_data_dir(exe_id: str) -> str | None:
    """The browser's User Data folder (Chrome/Edge/Chromium layout), or None."""
    import os
    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        return None
    rel = {"chrome": ("Google", "Chrome"), "edge": ("Microsoft", "Edge")}
    parts = rel.get(exe_id)
    return os.path.join(local, *parts, "User Data") if parts else None


def resolve_profile_dir(user_data_dir: str, profile_name: str) -> str:
    """Map the profile NAME the user sees ("Hridoy Roy") to its launch value ("Profile 4").

    Chrome keeps name → directory in `Local State` → profile.info_cache. Exact match
    wins, then a case-insensitive substring ("hridoy" finds "Hridoy Roy"). A miss is a
    loud ToolFailed listing the profile names that exist — never a silent default.
    """
    import json
    import pathlib
    state = pathlib.Path(user_data_dir) / "Local State"
    if not state.is_file():
        raise ToolFailed(f"no browser profiles found at {state} — is the browser installed?")
    try:
        data = json.loads(state.read_text(encoding="utf-8"))
        cache = (data.get("profile") or {}).get("info_cache") or {}
    except (OSError, ValueError) as exc:
        raise ToolFailed(f"could not read browser profiles from {state}: {exc}") from exc
    want = (profile_name or "").strip().casefold()
    names = {d: str(info.get("name", "")).strip() for d, info in cache.items()}

    def _squeeze(s: str) -> str:
        return s.replace(" ", "")          # a name written without spaces still finds the spaced one

    want_q = _squeeze(want)
    exact = [d for d, n in names.items() if want_q and _squeeze(n.casefold()) == want_q]
    loose = [d for d, n in names.items() if want_q and want_q in _squeeze(n.casefold())]
    match = (exact or loose)
    if not match:
        listing = ", ".join(sorted(n for n in names.values() if n)) or "(none)"
        raise ToolFailed(f"profile {profile_name!r} not found — available: {listing}")
    return match[0]


def browser_profile_arg(exe_id: str, profile_name: str) -> list[str]:
    """The argv fragment that opens `exe_id` in the named profile — or a loud refusal."""
    exe_id = exe_id.lower()
    # v13.25.12 audit: the name lands verbatim in ONE argv slot. For Firefox
    # ("-P", name) a name starting with "-" would be parsed as a FLAG, not a
    # profile — and separators have no place in a profile name either.
    if (not profile_name or profile_name.startswith("-")
            or "/" in profile_name or "\\" in profile_name
            or "\x00" in profile_name
            or profile_name != profile_name.strip()):
        raise ToolFailed(f"invalid browser profile name: {profile_name!r}")
    if exe_id not in PROFILE_ARG:
        raise ToolFailed(f"{exe_id} has no named profiles — only chrome/edge/firefox do")
    if exe_id == "firefox":
        # Firefox addresses profiles by the name itself, no Local State lookup.
        return ["-P", profile_name]
    root = profile_user_data_dir(exe_id)
    if root is None:
        raise ToolFailed("cannot locate the browser profile folder on this machine")
    return [PROFILE_ARG[exe_id] + resolve_profile_dir(root, profile_name)]


def installed_path(spec: dict) -> str:
    """First candidate that exists on this machine — or a loud, specific refusal."""
    import pathlib
    for raw in candidates(spec):
        if pathlib.Path(raw).exists():
            return raw
    raise ToolFailed("application not installed here (checked: "
                     + ", ".join(candidates(spec)) + ")")


#: well-known folder NAMES the model/voice may say out loud (spec §5F:
#: "Open Downloads") — resolved against the real user profile, never guessed.
KNOWN_FOLDERS = {
    "downloads": "Downloads", "documents": "Documents", "desktop": "Desktop",
    "pictures": "Pictures", "music": "Music", "videos": "Videos",
    "home": "", "user": "",
}


def resolve_folder(raw: str) -> str:
    """A known folder name or an absolute path → a REAL existing directory, or
    a loud ToolFailed. Nothing launches until this passes: user text can only
    name a directory that already exists (no injection, no shell)."""
    import os
    import re as _re
    import pathlib as _pathlib
    s = (raw or "").strip().strip('"')
    if not s:
        raise ToolFailed("folder is empty — say a name like 'downloads' or a full path")
    key = s.casefold().rstrip("\\/")
    if key in KNOWN_FOLDERS:
        base = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        if not base:
            raise ToolFailed("cannot resolve the user profile folder on this machine")
        cand = _pathlib.Path(base) / KNOWN_FOLDERS[key] if KNOWN_FOLDERS[key] else _pathlib.Path(base)
    else:
        s2 = os.path.expandvars(s)
        s2 = _re.sub(r"%([^%]+)%",
                     lambda m: os.environ.get(m.group(1), m.group(0)), s2)
        cand = _pathlib.Path(s2)
    try:
        if not cand.is_dir():
            raise ToolFailed(f"no such folder: {cand} (it must exist as a directory)")
    except OSError as exc:
        raise ToolFailed(f"cannot read folder {cand}: {exc}") from exc
    return str(cand)


#: the only URI shapes the shell door will ever see (v7.1: ms-settings + the web)
SAFE_URI_PREFIXES = ("ms-settings:", "http://", "https://")

MAX_URL_CHARS = 2048


def validate_web_url(url: str) -> str:
    """http/https only, host required — `open_url`'s contract check, before any backend.

    A refusal here is `E_SCHEMA_INVALID`: the model (or a voice transcript) asked for
    something the contract forbids, and the answer must say so rather than open a
    file: or javascript: link through the shell.
    """
    if not isinstance(url, str) or not url.strip():
        raise AuraError("url must be a non-empty string", code=Code.E_SCHEMA_INVALID)
    url = url.strip()
    if len(url) > MAX_URL_CHARS:
        raise AuraError(f"url longer than {MAX_URL_CHARS} characters",
                        code=Code.E_SCHEMA_INVALID)
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise AuraError(f"only http/https urls are allowed: {url!r}",
                        code=Code.E_SCHEMA_INVALID)
    return url


class LauncherBackend(Protocol):
    def launch(self, exe_id: str, spec: dict) -> dict: ...
    def start_uri(self, uri: str) -> dict: ...
    def open_folder(self, path: str) -> dict: ...  # v13.12 P0 (spec §5F)


@dataclass
class AppLauncher:
    """The action layer: a backend or a loud refusal, same shape as Uia/WindowsInput.

    The existence check (candidates → installed path) belongs to the *real* backend,
    because "is this path here" is a platform fact: `WindowsLauncher` answers it on
    Windows and lists where it looked; a test fake answers for itself.
    """

    backend: LauncherBackend | None = None

    def _require(self) -> LauncherBackend:
        if self.backend is None:
            raise ToolFailed("no app launcher backend installed (needs Windows: subprocess + user32)")
        return self.backend

    def launch(self, exe_id: str, spec: dict) -> dict:
        return self._require().launch(exe_id, spec)

    def start_uri(self, uri: str) -> dict:
        return self._require().start_uri(uri)

    def open_folder(self, path: str) -> dict:
        return self._require().open_folder(path)


class WindowsLauncher:
    """Real OS calls. Windows only; every import happens inside the method that needs it."""

    def launch(self, exe_id: str, spec: dict) -> dict:
        path = installed_path(spec)      # platform fact first: is the app actually here?
        # v7.9.2: a named browser profile ("open in the signed-in profile") arrives as a
        # prepared flag list in the spec copy — still no shell, just argv flags.
        profile = str(spec.get("profile") or "").strip()
        args = [path] + list(spec.get("profile_args") or [])
        before = self._hwnd_snapshot()   # P0.1: windows existing BEFORE this launch
        import subprocess
        try:
            proc = subprocess.Popen(args, shell=False)   # fixed path; only profile flags
        except OSError as exc:
            raise ToolFailed(f"could not start {path}: {exc}") from exc
        title = self._wait_window(proc.pid, timeout=3.0)
        # v13.12 P0 — the central WindowManager's verdict rides in the evidence:
        # pid first (this process), then the app's title token for Chrome-style
        # single-instance handoffs. A started process is NOT success —
        # `activation` says whether the user can actually SEE the window.
        # P0.1 FIX 3: the token fallback is now hinted — the RIGHT browser's
        # window class + title suffix only, with windows that appeared during
        # THIS launch ranked first; a lookalike window is never picked just
        # for containing the word "chrome".
        token = title or self._app_title_token(path, exe_id)
        hints = self._app_window_hints(path, exe_id)
        # v13.25.13: 8s activation budget — a cold Chrome on the field HP
        # takes longer than the old 1.5s default to put a window up; the
        # poll breaks the moment the window foregrounds, so fast launches
        # pay nothing.
        act = (self.activate_window(proc.pid, token, timeout=8.0, hints=hints,
                                    exclude_hwnds=before) if token
               else self._activation_unavailable("no window token for this app"))
        # v13.26.47 (audit W-01): five-stage truth at the top level —
        # `stage_status` says how far activation actually got; never let
        # "launched" read as "foreground".
        from .window_manager import window_stage_status
        _status, _stages = window_stage_status(act)
        return {"exe_id": exe_id, "pid": proc.pid, "path": path,
                "window_title": title, "launched": True,
                "activated_window": act.get("activated_title") or None,
                "activation": act,
                "stages": {"launched": True, **_stages},
                "stage_status": _status,
                **({"profile": profile} if profile else {})}

    #: v13.12 P0 — the ONE activation entry point: the central WindowManager
    #: (find by pid then token → restore → activate → VERIFY GetForegroundWindow
    #: → bounded retry) and its structured §7 verdict. AURA's own window is
    #: never a target; Windows blocking activation is an honest
    #: `foreground: false`, never a claimed success.
    def activate_window(self, pid: int | None, token: str, timeout: float = 1.5,
                        *, hints: dict | None = None,
                        exclude_hwnds: set | None = None) -> dict:
        """THE activation seam (P0.1: hint-aware). `hints` carries the FIX 3
        identity constraints — prefer_classes / title_suffixes — and
        `exclude_hwnds` is the PRE-launch snapshot. What WindowManager ranks
        as `new_hwnds` (+100 'appeared during this launch') is the DIFFERENCE:
        windows on screen now that were NOT in that snapshot.

        v13.24 field audit (user report): this seam used to forward the
        before-set AS new_hwnds, so every pre-existing window received the
        +100 fresh bonus and the genuinely new window received none —
        exactly inverted. Fixed here, the one seam launch(), start_uri()
        and open_folder() all pass through."""
        hints = hints or {}
        new_hwnds = None
        if exclude_hwnds is not None:
            try:
                before = {int(h) for h in exclude_hwnds}
                new_hwnds = self._hwnd_snapshot() - before
            except Exception:  # noqa: BLE001 — ranking degrades, honesty does not
                new_hwnds = None
        try:
            return WindowManager().activate(
                pid=pid, token=token or None, timeout=timeout,
                prefer_classes=hints.get("prefer_classes"),
                title_suffixes=hints.get("title_suffixes"),
                new_hwnds=new_hwnds)
        except Exception as exc:  # noqa: BLE001 — activation never breaks the launch
            return {"success": False, "window_found": False, "foreground": False,
                    "error": f"activation failed: {type(exc).__name__}: {exc}"[:200],
                    "note": "the window was opened, but it could not be activated"}

    @staticmethod
    def _hwnd_snapshot() -> set:
        """The set of top-level hwnds right now (best effort): the 'before'
        picture that lets activation prefer a window created by THIS launch
        over a pre-existing unrelated one. Empty when Windows is unavailable."""
        try:
            return {int(w["hwnd"]) for w in WindowManager().enumerate_windows()}
        except Exception:  # noqa: BLE001 — ranking degrades, honesty does not
            return set()

    #: P0.1 FIX 3 — window classes that mark a real browser top-level window.
    #: Chromium browsers share Chrome_WidgetWin_1; Firefox has its own class;
    #: Explorer folders are CabinetWClass; UWP Settings hosts in
    #: ApplicationFrameWindow. Requiring the class stops a Notepad titled
    #: "youtube notes" from ever being activated for a browser launch.
    BROWSER_CLASSES = ("Chrome_WidgetWin_1", "MozillaWindowClass")
    BROWSER_SUFFIXES = ("- google chrome", "- microsoft edge", "— mozilla firefox",
                        "- mozilla firefox", "- brave", "- opera", "- vivaldi")

    @staticmethod
    def _uri_window_hints(uri: str) -> dict:
        """Identity hints for a URI launch (P0.1 FIX 3): the token to match
        PLUS the window kind it may match — browsers only for web links
        (the system default browser, whoever it is), Settings' frame class
        for ms-settings:. A YouTube link therefore activates a BROWSER
        window showing YouTube — never an unrelated window that merely
        mentions the word."""
        u = (uri or "").strip()
        if u.startswith("ms-settings:"):
            return {"token": "Settings",
                    "prefer_classes": ("ApplicationFrameWindow",),
                    "title_suffixes": ()}
        if u.startswith(("http://", "https://")):
            label = WindowsLauncher._uri_window_token(u)
            return {"token": label,
                    "prefer_classes": WindowsLauncher.BROWSER_CLASSES,
                    "title_suffixes": WindowsLauncher.BROWSER_SUFFIXES}
        return {"token": "", "prefer_classes": (), "title_suffixes": ()}

    @staticmethod
    def _app_window_hints(path: str, exe_id: str) -> dict:
        """Identity hints for a direct exe launch (P0.1 FIX 3): pid identity
        is tried first by the WindowManager; these hints govern ONLY the
        single-instance fallback (Chrome/Edge/Firefox reuse an existing
        process), where the token alone could match the wrong browser."""
        stem = (path or "").rsplit("\\", 1)[-1].rsplit("/", 1)[-1].lower()
        stem = stem.rsplit(".", 1)[0] if stem else (exe_id or "").lower()
        if stem == "chrome":
            return {"prefer_classes": ("Chrome_WidgetWin_1",),
                    "title_suffixes": ("- google chrome",)}
        if stem in ("msedge", "edge"):
            return {"prefer_classes": ("Chrome_WidgetWin_1",),
                    "title_suffixes": ("- microsoft edge",)}
        if stem == "firefox":
            return {"prefer_classes": ("MozillaWindowClass",),
                    "title_suffixes": ("— mozilla firefox", "- mozilla firefox")}
        if stem == "explorer":
            return {"prefer_classes": ("CabinetWClass",), "title_suffixes": ()}
        if stem == "systemsettings" or (exe_id or "").lower() == "settings":
            return {"prefer_classes": ("ApplicationFrameWindow",),
                    "title_suffixes": ()}
        return {"prefer_classes": (), "title_suffixes": ()}

    @staticmethod
    def _activation_unavailable(reason: str) -> dict:
        return {"success": False, "window_found": False, "foreground": False,
                "error": reason, "note": None}

    @staticmethod
    def activate_title(token: str, timeout: float = 1.5) -> str:
        """Compat wrapper (v13.12 round 2 interface): the activated window's
        title, or '' when nothing matched or Windows is unavailable. New code
        reads `activation` from `activate_window`'s structured result."""
        if not (token or "").strip():
            return ""
        try:
            res = WindowManager().activate(token=token, timeout=timeout)
        except Exception:  # noqa: BLE001
            return ""
        return str(res.get("activated_title") or "")

    @staticmethod
    def _uri_window_token(uri: str) -> str:
        """The window-title token a URI should open INTO (v13.12):
        http(s) → the host's first label (www.youtube.com → 'youtube'),
        ms-settings: → 'Settings', anything else → '' (no guess, no activate)."""
        u = (uri or "").strip()
        if u.startswith(("http://", "https://")):
            host = u.split("://", 1)[1].split("/", 1)[0].split("?", 1)[0]
            host = host.split("@")[-1].split(":")[0]
            label = host.split(".")[0].lower()
            if label in ("www", "com", "co", "org", "net") and "." in host:
                parts = host.split(".")
                label = parts[1].lower() if len(parts) > 1 else ""
            return label
        if u.startswith("ms-settings:"):
            return "Settings"
        return ""

    @staticmethod
    def _wait_window(pid: int, timeout: float) -> str:
        import time
        deadline = time.monotonic() + timeout
        while True:
            title = WindowsLauncher.window_title_for(pid)
            if title or time.monotonic() >= deadline:
                return title
            time.sleep(0.15)

    @staticmethod
    def _app_title_token(path: str, exe_id: str) -> str:
        """Title token for a launched app when the OS gave us no window on the
        pid (browser single-instance handoff): the exe stem, with the names
        Windows titles do not literally contain."""
        stem = (path or "").rsplit("\\", 1)[-1].rsplit("/", 1)[-1].lower()
        stem = stem.rsplit(".", 1)[0] if stem else (exe_id or "").lower()
        # v13.26.47: SystemSettings.exe's window is titled just "Settings" —
        # the stem "systemsettings" never substring-matches it (field log
        # 2027-01-02: token='systemsettings' found nothing).
        special = {"msedge": "edge", "explorer": "explorer",
                   "settings": "settings", "systemsettings": "settings"}
        return special.get(stem, stem)

    @staticmethod
    def window_title_for(pid: int) -> str:
        """First visible top-level window owned by `pid` — '' when none yet."""
        import ctypes
        from ctypes import wintypes
        from .window_manager import _configure_user32, _shared_enum_cb_type
        user32 = _configure_user32(ctypes.windll.user32, ctypes)
        found: list[str] = []
        # v13.22.1: the ONE shared callback type (see window_manager) — a
        # private type here was part of the field EnumWindows crashes.
        enum_type = _shared_enum_cb_type(ctypes)

        def cb(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            lpid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(lpid))
            if lpid.value == pid:
                buf = ctypes.create_unicode_buffer(512)
                if user32.GetWindowTextW(hwnd, buf, 512):
                    found.append(buf.value)
            return True

        try:
            user32.EnumWindows(enum_type(cb), 0)
        except Exception:  # noqa: BLE001 — a polling helper must never crash a launch
            return found[0] if found else ""
        return found[0] if found else ""

    def open_folder(self, path: str) -> dict:
        """v13.12 P0 (spec §5F): File Explorer AT a validated directory. The
        path passed `resolve_folder` before this runs — an existing directory
        only, argv only, no shell. The window is then activated through the
        central WindowManager like every other launch."""
        import subprocess
        explorer = installed_path(ALLOW["explorer"])
        resolved = str(path)
        before = self._hwnd_snapshot()   # P0.1: pre-launch picture (fresh window first)
        try:
            proc = subprocess.Popen([explorer, resolved], shell=False)
        except OSError as exc:
            raise ToolFailed(f"could not open {resolved}: {exc}") from exc
        title = self._wait_window(proc.pid, timeout=3.0)
        # Explorer often reuses its shell process — fall back to the folder's
        # own name, then the generic 'File Explorer' title token. P0.1 FIX 3:
        # only REAL Explorer windows (CabinetWClass) are eligible — a browser
        # tab titled "Downloads" must never be activated for a folder open.
        token = title or pathlib.PureWindowsPath(resolved).name or "explorer"
        act = self.activate_window(proc.pid, token, timeout=8.0,
                                   hints={"prefer_classes": ("CabinetWClass",)},
                                   exclude_hwnds=before)
        # v13.26.6 honesty: "opened" only means the process started. The
        # user asked for the folder IN FRONT of them — `foreground` inside
        # the activation verdict is the real answer, and this line makes
        # sure the planner says so plainly instead of claiming success.
        fg_note = ("the folder window is now in front (verified foreground)"
                   if act.get("foreground")
                   else "NOTE: the folder opened but Windows kept it in the "
                        "background (foreground=false) — tell the user it is "
                        "behind other windows and name the taskbar button; "
                        "do NOT claim it is in front")
        return {"opened": True, "path": resolved, "pid": proc.pid,
                "window_title": title or None,
                "activated_window": act.get("activated_title") or None,
                "foreground": bool(act.get("foreground")),
                "activation_note": fg_note,
                "activation": act}

    def start_file(self, path: str) -> dict:
        """v13.15: open a local media file with its default player. Same
        ShellExecute door as start_uri; the web-prefix check does not apply —
        the path guard already confined this file to the user's folders."""
        import os
        try:
            os.startfile(path)  # noqa: S606 — default player, same trust as start_uri
        except OSError as exc:
            raise ToolFailed(f"could not open {path!r}: {exc}") from exc
        return {"path": path, "opened": True}

    def start_uri(self, uri: str) -> dict:
        if not uri.startswith(SAFE_URI_PREFIXES):
            raise ToolFailed(f"refusing unsafe uri: {uri}")
        import os
        before = self._hwnd_snapshot()   # P0.1: pre-launch window picture
        # v13.25.7 (user directive 2026-12-26): web links ALWAYS open in
        # Chrome — never the system-default browser (Edge on this PC). Only
        # when Chrome is genuinely not installed (or refuses to start) do we
        # fall back to the shell default, and the evidence says which ran.
        browser = "system-default"
        proc_pid = None
        launched = False
        if uri.startswith(("http://", "https://")):
            try:
                chrome_path = installed_path(ALLOW["chrome"])
            except ToolFailed:
                chrome_path = None
            if chrome_path:
                import subprocess
                try:
                    proc = subprocess.Popen([chrome_path, uri], shell=False)
                    proc_pid, launched, browser = proc.pid, True, "chrome"
                except OSError:
                    launched = False
        if not launched:
            try:
                os.startfile(uri)      # ShellExecute: ms-settings sections and http(s) links
            except OSError as exc:
                raise ToolFailed(f"Windows shell refused {uri}: {exc}") from exc
        # v13.12 P0 — os.startfile hands the URL to the browser's EXISTING
        # window, which stays behind everything. The central WindowManager
        # brings the target to the front AND verifies it (spec §4); the full
        # verdict rides in the evidence so the reply reflects what really
        # happened — and nothing else is ever minimized.
        # P0.1 FIX 3: match by identity, not by word — a browser-class window
        # (right suffix preferred, newly-appeared window first) for links,
        # Settings' own frame class for ms-settings:. An unrelated window
        # that merely CONTAINS the host word is never activated.
        hints = self._uri_window_hints(uri)
        token = hints["token"]
        act = (self.activate_window(proc_pid, token, hints=hints, timeout=8.0,
                                    exclude_hwnds=before) if token
               else self._activation_unavailable(f"no window token for {uri!r}"))
        # v13.25.7 — if the title token had not settled within the window
        # (page still loading → title not yet the new page), activate the
        # BROWSER window itself: class-only identity (Chrome_WidgetWin_1 /
        # MozillaWindowClass), never a lookalike app. This is the field
        # symptom "it opened but stayed behind AURA".
        if uri.startswith(("http://", "https://")) and act.get("window_found") is False:
            fb_hints = {"prefer_classes": self.BROWSER_CLASSES,
                        "title_suffixes": self.BROWSER_SUFFIXES}
            act2 = self.activate_window(proc_pid, "", hints=fb_hints, timeout=8.0,
                                        exclude_hwnds=before)
            if act2.get("window_found"):
                act2["activation_fallback"] = "browser-class"
                act = act2
        return {"uri": uri, "shell_accepted": True, "browser": browser,
                "activated_window": act.get("activated_title") or None,
                "activation": act}
