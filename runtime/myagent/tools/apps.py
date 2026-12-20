"""App allow-list + the v7.1 launcher: `open_app` really launches, or says why it cannot.

`open_app` takes a key, never a command line. The allow-list is the only vocabulary; a
machine without the app fails with the candidate paths it checked instead of pretending.
The OS calls live behind an injected backend (ADR-011): `WindowsLauncher` starts the
resolved path with `subprocess.Popen([path], shell=False)` — no shell, no arguments, no
user-controlled string ever reaches the command line — then looks for a visible window
belonging to that pid so the evidence carries a real `pid` and `window_title`.

`start_uri` is the shared shell door: `open_windows_settings` walks it with
`ms-settings:` URIs and `open_url` walks it with http(s) links. The prefix allow-list
lives here — anything else (file:, javascript:, a UNC path) never reaches ShellExecute.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlparse

from ..errors import AuraError, Code, ToolFailed

# System-wide locations only — no user-profile paths (portability rule), candidates
# checked in order so both Program Files layouts work.
ALLOW: dict[str, dict] = {
    "notepad": {"path": r"C:\Windows\System32\notepad.exe", "title": "Notepad"},
    "explorer": {"path": r"C:\Windows\explorer.exe", "title": "File Explorer"},
    "calc": {"path": r"C:\Windows\System32\calc.exe", "title": "Calculator"},
    "mspaint": {"path": r"C:\Windows\System32\mspaint.exe", "title": "Paint"},
    "winword": {"path": r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
                "title": "Word"},
    "excel": {"path": r"C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE",
              "title": "Excel"},
    "chrome": {"path": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
               "title": "Chrome",
               "candidates": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"]},
    "edge": {"path": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
             "title": "Edge",
             "candidates": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]},
    "firefox": {"path": r"C:\Program Files\Mozilla Firefox\firefox.exe", "title": "Firefox",
                "candidates": [r"C:\Program Files\Mozilla Firefox\firefox.exe",
                               r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe"]},
    "settings": {"path": r"C:\Windows\ImmersiveControlPanel\SystemSettings.exe",
                 "title": "Settings"},
    "taskmgr": {"path": r"C:\Windows\System32\Taskmgr.exe", "title": "Task Manager"},
}


def resolve_app(exe_id: str) -> dict:
    spec = ALLOW.get(exe_id.lower())
    if spec is None:
        raise AuraError(f"app {exe_id!r} is not on the allow-list — available: {', '.join(sorted(ALLOW))}",
                        code=Code.E_SCOPE_DENIED)
    return spec


def candidates(spec: dict) -> list[str]:
    return list(spec.get("candidates") or [spec["path"]])


def installed_path(spec: dict) -> str:
    """First candidate that exists on this machine — or a loud, specific refusal."""
    import pathlib
    for raw in candidates(spec):
        if pathlib.Path(raw).exists():
            return raw
    raise ToolFailed("application not installed here (checked: "
                     + ", ".join(candidates(spec)) + ")")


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


class WindowsLauncher:
    """Real OS calls. Windows only; every import happens inside the method that needs it."""

    def launch(self, exe_id: str, spec: dict) -> dict:
        path = installed_path(spec)      # platform fact first: is the app actually here?
        import subprocess
        try:
            proc = subprocess.Popen([path], shell=False)   # fixed path, no arguments
        except OSError as exc:
            raise ToolFailed(f"could not start {path}: {exc}") from exc
        title = self._wait_window(proc.pid, timeout=3.0)
        return {"exe_id": exe_id, "pid": proc.pid, "path": path,
                "window_title": title, "launched": True}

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
    def window_title_for(pid: int) -> str:
        """First visible top-level window owned by `pid` — '' when none yet."""
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        found: list[str] = []
        enum_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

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

        user32.EnumWindows(enum_type(cb), 0)
        return found[0] if found else ""

    def start_uri(self, uri: str) -> dict:
        if not uri.startswith(SAFE_URI_PREFIXES):
            raise ToolFailed(f"refusing unsafe uri: {uri}")
        import os
        try:
            try:
                os.startfile(uri)      # ShellExecute: ms-settings sections and http(s) links
            except OSError as exc:
                raise ToolFailed(f"could not open {uri!r}: {exc}") from exc
        except OSError as exc:
            raise ToolFailed(f"Windows shell refused {uri}: {exc}") from exc
        return {"uri": uri, "shell_accepted": True}
