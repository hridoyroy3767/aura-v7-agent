"""v13.16.2 — autopsy round (user-requested A-to-Z review, 2026-12-25).

Bugs found by reading every line and fixed here:

1. POLICY HOLE: the filesystem allow-list guarded `path` but never `dest`,
   so copy/move/zip/unzip could write anywhere on disk (e.g. a Startup
   folder) while the source stayed inside the allowed folders. `dest` is
   now guarded by the same rule (DEST_VERBS).
2. CALCULATOR HANG: `9**9**9` made Python compute a number with hundreds
   of millions of digits (one short utterance → hang/OOM), `1e308*10`
   produced `inf` (invalid JSON evidence), and huge powers were unbounded.
   Exponents must now be plain literals ≤ 1000; non-finite and >4096-bit
   results are refused honestly.
3. SEARCH ROOTS: `search_files` walked a hardcoded home list that included
   Pictures (not an allowed root) and ignored custom policy roots. It now
   searches the engine's actual allow roots.
4. RENAME CRASH: Windows-invalid names (`a:b`, trailing dot) reached
   `Path.rename` and raised raw OSError. Validated up front → ToolFailed.
5. DOCX TABLES: table cell text was silently dropped from read_document.
6. DEAD PARK: `_park_voice_approval` + the pending_approval log branch were
   unreachable since v13.14.2 (no CONFIRM verdicts exist) — removed so the
   "card" has no machinery left to resurrect.
"""
from __future__ import annotations

import pathlib

import pytest

from myagent.errors import ToolFailed
from myagent.policy.policy import PolicyEngine, Verdict
from myagent.tools import executor as ex_mod
from myagent.tools.executor import Executor

ROOT = pathlib.Path(__file__).resolve().parent.parent


# ── 1. dest allow-list guard ─────────────────────────────────────────────────

def test_dest_outside_allow_list_is_denied(tmp_path):
    eng = PolicyEngine(allow_roots=(tmp_path,))
    inside = str(tmp_path / "a.txt")
    outside = str(tmp_path.parent / "evil-out.txt")
    # v13.25.10: inside-roots copy/move/zip now park for approval instead
    # of executing instantly — the outside-roots DENY below is unchanged.
    assert eng.decide("copy_file", {"path": inside, "dest": str(tmp_path / "b.txt")}).verdict is Verdict.CONFIRM
    assert eng.decide("copy_file", {"path": inside, "dest": outside}).verdict is Verdict.DENY
    assert eng.decide("move_file", {"path": inside, "dest": outside}).verdict is Verdict.DENY
    assert eng.decide("zip_folder", {"path": str(tmp_path), "dest": outside}).verdict is Verdict.DENY
    assert eng.decide("unzip_archive", {"path": inside, "dest": outside}).verdict is Verdict.DENY
    # no explicit dest → default beside the source: parks (path guard ran)
    assert eng.decide("zip_folder", {"path": str(tmp_path)}).verdict is Verdict.CONFIRM
    # dest = an existing folder inside the roots is fine
    sub = tmp_path / "sub"
    sub.mkdir()
    assert eng.decide("move_file", {"path": inside, "dest": str(sub)}).verdict is Verdict.CONFIRM


# ── 2. calculate hardening ───────────────────────────────────────────────────

def test_calculate_refuses_towers_overflow_and_huge_results(tmp_path):
    ex = Executor()
    for bad in ("9**9**9", "2**(3**2)", "2**1001", "2**-1001", "1e308*10",
                "999**999", "10**4000"):
        with pytest.raises(ToolFailed):
            ex_mod._calculate(ex, {"expression": bad})
    assert ex_mod._calculate(ex, {"expression": "2**10"})["result"] == 1024
    assert ex_mod._calculate(ex, {"expression": "2**-2"})["result"] == 0.25
    assert ex_mod._calculate(ex, {"expression": "999**9"})["result"] == 999 ** 9


# ── 3. search roots follow the policy ────────────────────────────────────────

def test_search_files_uses_engine_allow_roots(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(parents=True)
    (docs / "report.pdf").write_bytes(b"%PDF")
    pics = tmp_path / "Pictures"
    pics.mkdir()
    (pics / "report-photo.png").write_bytes(b"png")
    ex = Executor()
    ex.engine = PolicyEngine(allow_roots=(docs,))
    out = ex_mod._search_files(ex, {"query": "report"})
    paths = [m["path"] for m in out["matches"]]
    assert any(p.endswith("report.pdf") for p in paths)
    assert not any("Pictures" in p for p in paths)   # outside the roots: not searched


# ── 4. rename name validation ────────────────────────────────────────────────

def test_rename_refuses_windows_invalid_names(tmp_path):
    ex = Executor()
    src = tmp_path / "a.txt"
    src.write_text("x", encoding="utf-8")
    for bad in ("a:b", "a*b", "name.", "name ", "a|b", "a?b"):
        with pytest.raises(ToolFailed):
            ex_mod._rename_file(ex, {"path": str(src), "new_name": bad})
    out = ex_mod._rename_file(ex, {"path": str(src), "new_name": "good name.txt"})
    assert out["to"].endswith("good name.txt")


# ── 5. docx tables ───────────────────────────────────────────────────────────

def test_read_document_includes_docx_table_text(tmp_path):
    docx = pytest.importorskip("docx")
    d = docx.Document()
    d.add_paragraph("intro line")
    tbl = d.add_table(rows=1, cols=2)
    tbl.rows[0].cells[0].text = "rent-cell-550"
    tbl.rows[0].cells[1].text = "water-cell-220"
    p = tmp_path / "t.docx"
    d.save(str(p))
    out = ex_mod._read_document(Executor(), {"path": str(p)})
    assert "rent-cell-550" in out["text"] and "water-cell-220" in out["text"]
    assert "intro line" in out["text"]


# ── 6. dead park machinery is gone ───────────────────────────────────────────

def test_voice_park_machinery_back_for_high_impact_verbs():
    # v13.25.3: the park machinery the v13.16.2 autopsy found dead (and
    # removed) is the live path again for the five CONFIRM verbs — chat parks
    # via `approvals`, voice via `pending_approval`. ipc.py itself stays
    # free of the mechanism (it is runtime-level, not transport-level).
    runtime = (ROOT / "runtime/myagent/runtime.py").read_text(encoding="utf-8")
    ipc = (ROOT / "runtime/myagent/api/ipc.py").read_text(encoding="utf-8")
    assert "pending_approval" in runtime
    assert "pending_approval" not in ipc
