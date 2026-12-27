"""v13.19 — live Office COM (hybrid GUI+API, step 2).

Step 1 (v13.18) edits Office *files* through their native libraries
(python-docx / openpyxl). Step 2 drives the already-running Word/Excel
*windows* through COM automation — the apps' own object model — for the
jobs a file API cannot do: text at the Word cursor in the document the
user already has open, a value into the active Excel workbook (whose file
may be locked by Excel itself, which is exactly why step 1 fails there
honestly and this path exists).

House style, same as windows_uia.py: a Protocol the handlers depend on, a
real Windows implementation built lazily (construction is free; the COM
import happens at call time), and ``ToolFailed`` — never a fabricated
result — when the backend or the app is missing:

* pywin32 not installed          → "needs pywin32" (loud, named)
* Word/Excel not running         → status says running=False (data);
                                    a write verb fails naming the closed app
* app running, nothing open      → writes fail naming the empty document list

Every write verifies by reading back through the same object model
(document text length delta / cell value re-read) before reporting success.
"""
from __future__ import annotations

from typing import Any, Protocol

from ..errors import ToolFailed

WORD_PROGID = "Word.Application"
EXCEL_PROGID = "Excel.Application"


def normalize_cell_address(address: Any) -> str:
    """`$b$3` / ` b3 ` → `B3`; anything that is not letters+row (>=1) is a
    named ToolFailed. Pure python — testable off-Windows."""
    key = str(address or "").strip().upper().replace("$", "")
    try:
        from openpyxl.utils.cell import coordinate_from_string
        _col, row = coordinate_from_string(key)
    except Exception:  # noqa: BLE001 — bad address, bad import: both named below
        raise ToolFailed(
            f"invalid cell address {address!r} — use a letter+number like B3") from None
    if row < 1:
        raise ToolFailed(f"invalid cell address {address!r} — rows start at 1")
    return key


class OfficeLiveBackend(Protocol):
    """The surface the executor's office verbs depend on (fakes implement it)."""

    def word_status(self) -> dict: ...
    def excel_status(self) -> dict: ...
    def word_insert_text(self, text: str) -> dict: ...
    def excel_set_cell(self, address: str, value: Any, sheet: str | None) -> dict: ...


class ComOfficeLive:
    """The real COM backend. Windows + a running Office only; every failure
    is a named ToolFailed. (# pragma: no cover — COM cannot run here.)"""

    # ── plumbing ───────────────────────────────────────────────────────────
    def _active(self, progid: str, required: bool = True):
        try:
            import win32com.client  # pywin32 (already a dependency)
        except ImportError as exc:
            raise ToolFailed(
                "live Office control needs pywin32 (win32com), which is not "
                "installed on this machine") from exc
        try:
            return win32com.client.GetActiveObject(progid)
        except Exception as exc:  # noqa: BLE001 — COM down / app closed
            if required:
                raise ToolFailed(
                    f"{progid.split('.')[0]} is not running — open it first "
                    "(or use the file verbs write_document / edit_spreadsheet)") from exc
            return None

    # ── read-only status ───────────────────────────────────────────────────
    def word_status(self) -> dict:  # pragma: no cover - Windows only
        app = self._active(WORD_PROGID, required=False)
        if app is None:
            return {"app": "Word", "running": False, "documents": []}
        return {"app": "Word", "running": True,
                "documents": [d.Name for d in app.Documents]}

    def excel_status(self) -> dict:  # pragma: no cover - Windows only
        app = self._active(EXCEL_PROGID, required=False)
        if app is None:
            return {"app": "Excel", "running": False, "documents": []}
        return {"app": "Excel", "running": True,
                "documents": [wb.Name for wb in app.Workbooks]}

    # ── writes, verified by read-back ──────────────────────────────────────
    def word_insert_text(self, text: str) -> dict:  # pragma: no cover - Windows only
        app = self._active(WORD_PROGID)
        if app.Documents.Count == 0:
            raise ToolFailed("Word is running but no document is open — "
                             "open one first, then ask me again")
        doc = app.ActiveDocument
        before = len(doc.Content.Text)
        app.Selection.TypeText(text)
        after = len(doc.Content.Text)
        delta = after - before
        if delta <= 0:
            raise ToolFailed(
                f"Word ({doc.Name}) reports no text was inserted — nothing changed")
        return {"document": doc.Name, "inserted_chars": delta,
                "expected_chars": len(text), "verified": True}

    def excel_set_cell(self, address: str, value: Any,
                       sheet: str | None) -> dict:  # pragma: no cover - Windows only
        app = self._active(EXCEL_PROGID)
        if app.Workbooks.Count == 0:
            raise ToolFailed("Excel is running but no workbook is open — "
                             "open one first, then ask me again")
        wb = app.ActiveWorkbook
        if sheet:
            try:
                ws = wb.Worksheets(sheet)
            except Exception as exc:  # noqa: BLE001 — COM raises on a missing sheet
                raise ToolFailed(
                    f"no sheet named {sheet!r} in {wb.Name} — sheets here: "
                    f"{[s.Name for s in wb.Worksheets]}") from exc
        else:
            ws = wb.ActiveSheet
        try:
            ws.Range(address).Value = value
            got = ws.Range(address).Value
        except Exception as exc:  # noqa: BLE001 — COM rejects bad addresses/ranges
            raise ToolFailed(f"Excel refused cell {address}: {exc}") from exc
        if got != value:
            raise ToolFailed(
                f"Excel ({wb.Name}, sheet {ws.Name}) cell {address}: set "
                f"{value!r} but read back {got!r} — verification failed")
        return {"workbook": wb.Name, "sheet": ws.Name, "address": address,
                "value_set": value, "verified": True}


#: the backend the executor builds when none was injected (construction is
#: free — the COM import happens inside the first call).
OfficeLive = ComOfficeLive
