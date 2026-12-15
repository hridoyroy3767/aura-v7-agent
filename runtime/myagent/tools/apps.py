"""App allow-list. `open_app` takes a key, never a command line.

Windows resolution happens in the Rust host; this module only says which keys exist and
where they usually live, so the runtime can refuse an unknown key before the OS is asked.
"""
from __future__ import annotations
from ..errors import AuraError, Code

ALLOW = {
    "notepad": {"path": r"C:\Windows\System32\notepad.exe", "title": "Notepad"},
    "explorer": {"path": r"C:\Windows\explorer.exe", "title": "File Explorer"},
    "calc": {"path": r"C:\Windows\System32\calc.exe", "title": "Calculator"},
    "mspaint": {"path": r"C:\Windows\System32\mspaint.exe", "title": "Paint"},
    "winword": {"path": r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE", "title": "Word"},
    "excel": {"path": r"C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE", "title": "Excel"},
    "chrome": {"path": r"C:\Program Files\Google\Chrome\Application\chrome.exe", "title": "Chrome"},
}


def resolve_app(exe_id: str) -> dict:
    spec = ALLOW.get(exe_id.lower())
    if spec is None:
        raise AuraError(f"app {exe_id!r} is not on the allow-list", code=Code.E_SCOPE_DENIED)
    return spec
