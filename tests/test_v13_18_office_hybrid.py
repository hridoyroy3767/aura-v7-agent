"""v13.18 — Office hybrid GUI+API, step 1: native file APIs (the user's go-ahead).

Before this round, Office work was GUI-only (and writing didn't exist at all:
``read_document`` reads PDF/DOCX/XLSX, but creating/editing a file meant
clicking and typing through Word/Excel). Step 1 uses the apps' native file
APIs — python-docx for Word, openpyxl for Excel (both already dependencies) —
with the GUI path untouched as fallback:

* ``write_document`` — create a NEW .docx (title + paragraphs), refuse
  overwrite (house no-overwrite rule), verify by re-opening and comparing
  every line.
* ``edit_spreadsheet`` — set cells by address in an .xlsx (create file/sheet
  when missing), verify by reading back; a file Excel holds open fails
  honestly naming the lock instead of half-writing.

Live-window COM (editing the already-open Word/Excel) is step 2, deliberately
not in this slice: file edits first, open-window automation next.
"""

import json
import sys
from pathlib import Path

import pytest

from myagent.errors import ToolFailed
from myagent.policy.policy import PolicyEngine
from myagent.tools import executor as ex_mod
from myagent.tools.executor import Executor

REPO = Path(__file__).resolve().parent.parent


# ── write_document (Word API) ──────────────────────────────────────────────
def test_write_document_creates_and_verifies(tmp_path):
    pytest.importorskip("docx")
    p = tmp_path / "note.docx"
    out = ex_mod._write_document(Executor(), {
        "path": str(p), "title": "আমার নোট",
        "paragraphs": ["প্রথম প্যারাগ্রাফ।", "Second paragraph."]})
    assert out["created"] is True and out["verified"] is True
    assert out["paragraphs"] == 2 and out["title"] == "আমার নোট"
    import docx
    texts = [par.text for par in docx.Document(str(p)).paragraphs]
    assert texts == ["আমার নোট", "প্রথম প্যারাগ্রাফ।", "Second paragraph."]


def test_write_document_refuses_overwrite_and_wrong_extension(tmp_path):
    pytest.importorskip("docx")
    p = tmp_path / "note.docx"
    p.write_bytes(b"")                                    # already there
    with pytest.raises(ToolFailed, match="already exists"):
        ex_mod._write_document(Executor(), {"path": str(p), "paragraphs": ["x"]})
    with pytest.raises(ToolFailed, match="\\.docx"):
        ex_mod._write_document(Executor(),
                               {"path": str(tmp_path / "note.txt"), "paragraphs": ["x"]})


def test_write_document_needs_some_content(tmp_path):
    with pytest.raises(ToolFailed, match="title and/or"):
        ex_mod._write_document(Executor(), {"path": str(tmp_path / "e.docx"),
                                            "paragraphs": []})


# ── edit_spreadsheet (Excel API) ───────────────────────────────────────────
def _read_cells(path, sheet=None):
    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    try:
        ws = wb[sheet] if sheet else wb.active
        return {c.coordinate: c.value for row in ws.iter_rows()
                for c in row if c.value is not None}
    finally:
        wb.close()


def test_edit_spreadsheet_creates_file_and_cells(tmp_path):
    pytest.importorskip("openpyxl")
    p = tmp_path / "data.xlsx"
    out = ex_mod._edit_spreadsheet(Executor(), {
        "path": str(p), "cells": {"A1": "Name", "B1": "Score", "B2": 42}})
    assert out["created_file"] is True and out["verified"] is True
    assert out["cells_set"] == 3 and out["cells_verified"] == 3
    assert _read_cells(p) == {"A1": "Name", "B1": "Score", "B2": 42}


def test_edit_spreadsheet_edits_in_place_and_new_sheet(tmp_path):
    pytest.importorskip("openpyxl")
    p = tmp_path / "data.xlsx"
    ex_mod._edit_spreadsheet(Executor(), {"path": str(p), "cells": {"A1": "keep"}})
    out = ex_mod._edit_spreadsheet(Executor(), {
        "path": str(p), "sheet": "হিসাব", "cells": {"C3": 7}})
    assert out["created_file"] is False and out["sheet"] == "হিসাব"
    assert _read_cells(p)["A1"] == "keep"                 # untouched cell survives
    assert _read_cells(p, "হিসাব") == {"C3": 7}


def test_edit_spreadsheet_bad_address_and_sheet_name(tmp_path):
    pytest.importorskip("openpyxl")
    p = tmp_path / "data.xlsx"
    with pytest.raises(ToolFailed, match="invalid cell address"):
        ex_mod._edit_spreadsheet(Executor(), {"path": str(p), "cells": {"1A": "x"}})
    with pytest.raises(ToolFailed, match="invalid cell address"):
        ex_mod._edit_spreadsheet(Executor(), {"path": str(p), "cells": {"A0": "x"}})
    with pytest.raises(ToolFailed, match="invalid sheet name"):
        ex_mod._edit_spreadsheet(Executor(), {"path": str(p), "sheet": "Bad/Name",
                                              "cells": {"A1": "x"}})
    with pytest.raises(ToolFailed, match="\\.xlsx"):
        ex_mod._edit_spreadsheet(Executor(), {"path": str(tmp_path / "d.xlsm"),
                                              "cells": {"A1": "x"}})


def test_edit_spreadsheet_locked_file_fails_honestly(tmp_path):
    # A directory wearing an .xlsx name stands in for Excel's lock: the open
    # must fail loudly (ToolFailed), never a raw OSError or a fake success.
    pytest.importorskip("openpyxl")
    p = tmp_path / "locked.xlsx"
    p.mkdir()
    with pytest.raises(ToolFailed, match="could not open"):
        ex_mod._edit_spreadsheet(Executor(), {"path": str(p), "cells": {"A1": "x"}})


def test_edit_spreadsheet_formula_is_written_not_falsely_verified(tmp_path):
    # openpyxl cannot recompute a formula's cached value, so the read-back
    # verification skips it and REPORTS the skip — never fakes a pass.
    pytest.importorskip("openpyxl")
    p = tmp_path / "f.xlsx"
    out = ex_mod._edit_spreadsheet(Executor(), {
        "path": str(p), "cells": {"B1": 5, "A1": "=SUM(B1:B2)"}})
    assert out["verified"] is True
    assert out["formulas_unverified"] == ["A1"]
    assert out["cells_verified"] == 1


# ── policy: both verbs obey the allowed-folders guard (path writes) ────────
def test_office_verbs_allowlisted_paths_only(tmp_path):
    eng = PolicyEngine(allow_roots=(tmp_path,))
    inside = eng.decide("write_document",
                        {"path": str(tmp_path / "n.docx"), "paragraphs": ["x"]})
    assert inside.verdict.value == "ALLOW"
    outside = eng.decide("write_document",
                         {"path": "/etc/evil.docx", "paragraphs": ["x"]})
    assert outside.verdict.value == "DENY"
    outside2 = eng.decide("edit_spreadsheet",
                          {"path": "/etc/evil.xlsx", "cells": {"A1": "x"}})
    assert outside2.verdict.value == "DENY"


# ── contract surface ───────────────────────────────────────────────────────
def test_office_verbs_wired_everywhere():
    assert "write_document" in ex_mod.TOOLS and "edit_spreadsheet" in ex_mod.TOOLS
    schema = (REPO / "contracts" / "tools.schema.json").read_text(encoding="utf-8")
    assert '"write_document"' in schema and '"edit_spreadsheet"' in schema
    voice = (REPO / "contracts" / "voice_tools.json").read_text(encoding="utf-8")
    assert '"write_document"' in voice and '"edit_spreadsheet"' in voice
    registry = json.loads((REPO / "contracts" / "tool_registry.json").read_text())
    by = {t["verb"]: t for t in registry}
    assert by["write_document"]["category"] == "Files & shell"
    assert by["edit_spreadsheet"]["category"] == "Files & shell"
    assert by["write_document"]["risk_class"] == "R2"
    assert by["edit_spreadsheet"]["verdict"] == "ALLOW"


def test_office_verbs_reachable_by_voice():
    sys.path.insert(0, str(REPO / "agent"))
    from gen_contracts import VOICE_RISK_OK
    assert {"write_document", "edit_spreadsheet"} <= set(VOICE_RISK_OK)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
