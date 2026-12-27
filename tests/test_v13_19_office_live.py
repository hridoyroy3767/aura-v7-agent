"""v13.19 — Office hybrid GUI+API, step 2: live COM against the OPEN window.

Step 1 (v13.18) edits Office *files* (python-docx / openpyxl). Step 2 drives
the already-running Word/Excel through COM — text at the Word cursor in the
document the user has open, a value into the active workbook (which step 1
honestly cannot touch while Excel holds the file lock):

* ``office_status`` (R1, read-only) — running flags + open document names.
  A closed app is data (``running: false``), never an error.
* ``office_insert_text`` (R2) — Selection.TypeText at the cursor, verified
  by Content.Text length delta.
* ``office_set_cell`` (R2) — Range(address).Value on the active (or named)
  sheet, verified by re-reading the cell.

The COM backend itself is Windows-only (# pragma: no cover there) — the
executor wiring, address normalization, and loud-failure behaviour are
pinned here with a fake injected backend, the house pattern.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from myagent.errors import ToolFailed
from myagent.tools import executor as ex_mod
from myagent.tools.executor import Executor
from myagent.tools.office_live import ComOfficeLive, normalize_cell_address

REPO = Path(__file__).resolve().parent.parent


class FakeOfficeLive:
    """Records every call; behaviour dialed per test."""

    def __init__(self):
        self.calls = []
        self.word = {"app": "Word", "running": True, "documents": ["report.docx"]}
        self.excel = {"app": "Excel", "running": False, "documents": []}

    def word_status(self):
        self.calls.append(("word_status",))
        return dict(self.word)

    def excel_status(self):
        self.calls.append(("excel_status",))
        return dict(self.excel)

    def word_insert_text(self, text):
        self.calls.append(("insert", text))
        return {"document": "report.docx", "inserted_chars": len(text),
                "expected_chars": len(text), "verified": True}

    def excel_set_cell(self, address, value, sheet):
        self.calls.append(("set_cell", address, value, sheet))
        return {"workbook": "book.xlsx", "sheet": sheet or "Sheet1",
                "address": address, "value_set": value, "verified": True}


def _ex(fake):
    ex = Executor()
    ex.office = fake
    return ex


# ── address normalization (pure python, backend-independent) ───────────────
def test_normalize_cell_address():
    assert normalize_cell_address("b3") == "B3"
    assert normalize_cell_address(" $A$1 ") == "A1"
    assert normalize_cell_address("AA100") == "AA100"
    for bad in ("1A", "A0", "", "A", "12", None):
        with pytest.raises(ToolFailed, match="invalid cell address"):
            normalize_cell_address(bad)


# ── status: closed app is data, not an error ───────────────────────────────
def test_office_status_passthrough():
    fake = FakeOfficeLive()
    out = ex_mod._office_status(_ex(fake), {})
    assert out["word"] == {"app": "Word", "running": True, "documents": ["report.docx"]}
    assert out["excel"]["running"] is False           # closed Excel = a fact
    assert fake.calls == [("word_status",), ("excel_status",)]


def test_office_status_without_backend_fails_loudly():
    # No injected backend → the lazy COM one is built; off-Windows pywin32 is
    # absent, and that must be a named ToolFailed, never a fabricated status.
    if importlib.util.find_spec("win32com") is not None:
        pytest.skip("pywin32 present — the COM path itself is Windows-only")
    with pytest.raises(ToolFailed, match="pywin32"):
        ex_mod._office_status(Executor(), {})


# ── insert text at the Word cursor ─────────────────────────────────────────
def test_office_insert_text_goes_to_the_live_backend():
    fake = FakeOfficeLive()
    out = ex_mod._office_insert_text(_ex(fake), {"text": "নমস্কার world"})
    assert fake.calls == [("insert", "নমস্কার world")]
    assert out["document"] == "report.docx" and out["verified"] is True
    assert "live-word-com" in out["via"]


def test_office_insert_text_empty_never_reaches_word():
    fake = FakeOfficeLive()
    with pytest.raises(ToolFailed, match="needs the text"):
        ex_mod._office_insert_text(_ex(fake), {"text": "   "})
    assert fake.calls == []


# ── set cell in the open workbook ──────────────────────────────────────────
def test_office_set_cell_normalizes_and_passes_sheet():
    fake = FakeOfficeLive()
    out = ex_mod._office_set_cell(_ex(fake), {"address": "$b$3", "value": 42})
    assert fake.calls == [("set_cell", "B3", 42, None)]
    assert out["address"] == "B3" and out["value_set"] == 42

    fake.calls.clear()
    ex_mod._office_set_cell(_ex(fake), {"address": "A1", "value": "x",
                                        "sheet": "হিসাব"})
    assert fake.calls == [("set_cell", "A1", "x", "হিসাব")]


def test_office_set_cell_bad_address_never_reaches_excel():
    fake = FakeOfficeLive()
    with pytest.raises(ToolFailed, match="invalid cell address"):
        ex_mod._office_set_cell(_ex(fake), {"address": "3B", "value": 1})
    assert fake.calls == []


def test_com_backend_missing_pywin32_is_named():
    if importlib.util.find_spec("win32com") is not None:
        pytest.skip("pywin32 present — COM paths are exercised on Windows")
    live = ComOfficeLive()
    with pytest.raises(ToolFailed, match="pywin32"):
        live.word_status()
    with pytest.raises(ToolFailed, match="pywin32"):
        live.word_insert_text("x")


# ── contract surface ───────────────────────────────────────────────────────
def test_office_live_verbs_wired_everywhere():
    for verb in ("office_status", "office_insert_text", "office_set_cell"):
        assert verb in ex_mod.TOOLS
    schema = (REPO / "contracts" / "tools.schema.json").read_text(encoding="utf-8")
    for verb in ("office_status", "office_insert_text", "office_set_cell"):
        assert f'"{verb}"' in schema
    voice = (REPO / "contracts" / "voice_tools.json").read_text(encoding="utf-8")
    for verb in ("office_status", "office_insert_text", "office_set_cell"):
        assert f'"{verb}"' in voice
    registry = {t["verb"]: t for t in
                json.loads((REPO / "contracts" / "tool_registry.json").read_text())}
    assert registry["office_status"]["risk_class"] == "R1"
    assert registry["office_insert_text"]["risk_class"] == "R2"
    assert registry["office_insert_text"]["category"] == "Files & shell"
    assert registry["office_set_cell"]["verdict"] == "ALLOW"


def test_office_live_risk_verbs_reachable_by_voice():
    sys.path.insert(0, str(REPO / "agent"))
    from gen_contracts import VOICE_RISK_OK
    assert {"office_insert_text", "office_set_cell"} <= set(VOICE_RISK_OK)
    assert "office_status" not in VOICE_RISK_OK        # R1 — direct voice, no set needed


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
