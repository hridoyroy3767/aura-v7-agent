"""v13.25.10 — runtime diagnostics honesty (P1 §6).

Pins:
- StatusProbe.snapshot() additions: python_version + process_rss_mb are
  process facts merged after the OS backend; unavailable reads stay None.
- embedding_stats(): enabled/model/indexed/total are real ledger reads;
  last_indexed_at comes from MAX(created_at) (None when nothing indexed).
- The generated contract: 85 verbs = 75 ALLOW / 9 CONFIRM / 1 DENY
  (the counts the System Status page now derives instead of hardcoding 46).
- Verifier evidence shapes exist for the newly-confirming file verbs and
  their siblings (without them an approved action reported FAILED after
  it had actually succeeded).
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.storage.db import Store, Vault  # noqa: E402
from myagent.tools.status import StatusProbe  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class _FakeBackend:
    def snapshot(self):
        return {"battery_percent": 80, "on_ac": True,
                "disk_free_bytes": 500_000_000_000,
                "disk_total_bytes": 1_000_000_000_000,
                "ram_percent": 40, "cpu_percent": 12,
                "network_connected": True, "checked_at": 123.0}


def test_snapshot_merges_process_facts_honestly():
    data = StatusProbe(_FakeBackend()).snapshot()
    assert data["cpu_percent"] == 12                       # backend fact kept
    assert "python_version" in data and "process_rss_mb" in data
    pv = data["python_version"]
    assert pv is None or re.fullmatch(r"\d+\.\d+(\.\d+)?", pv)
    rss = data["process_rss_mb"]
    assert rss is None or (isinstance(rss, float) and rss > 0)


def test_snapshot_without_backend_still_fails_loudly():
    from myagent.errors import ToolFailed
    try:
        StatusProbe(None).snapshot()
        raise AssertionError("missing backend must fail, not invent numbers")
    except ToolFailed:
        pass


class _FakeEmbedder:
    model = "fake-model"

    def configured(self):
        return True

    def embed(self, texts):
        return [[0.1] * 8 for _ in texts]


def test_embedding_stats_reports_ledger_truth(tmp_path):
    store = Store(tmp_path / "a.db", vault=Vault(b"k" * 32))
    from myagent.memory.manager import MemoryManager
    mgr = MemoryManager(store)                              # no embedder
    st = mgr.embedding_stats()
    assert st["enabled"] is False and st["indexed"] == 0
    assert st["last_indexed_at"] is None and st["total"] == 0

    mid = mgr.remember("একটা স্মৃতি", consent=True)
    mgr2 = MemoryManager(store, embedder=_FakeEmbedder())
    store.conn.execute(
        "INSERT INTO memory_embeddings(memory_id, model, dims, embedding, created_at) "
        "VALUES(?,?,?,?,?)", (mid, "fake-model", 8, b"\x00" * 32, 1755000000.0))
    st = mgr2.embedding_stats()
    assert st["enabled"] is True and st["model"] == "fake-model"
    assert st["indexed"] == 1 and st["total"] == 1
    assert st["last_indexed_at"] == 1755000000.0


def test_contract_verdict_counts_match_status_page_derivation():
    verbs = json.loads((ROOT / "contracts" / "tools.schema.json").read_text())["x-verbs"]
    from collections import Counter
    counts = Counter(s["verdict"] for s in verbs.values())
    assert len(verbs) == 85
    assert counts == {"ALLOW": 75, "CONFIRM": 9, "DENY": 1}


def test_verifier_shapes_exist_for_confirming_file_verbs():
    from myagent.orchestration.verifier import _REQUIRED
    for verb in ("move_file", "copy_file", "rename_file", "zip_folder",
                 "unzip_archive", "write_document", "edit_spreadsheet",
                 "empty_recycle_bin", "shutdown_pc", "cancel_shutdown"):
        assert verb in _REQUIRED, verb
    assert _REQUIRED["move_file"] == ("from", "to", "bytes")
    assert "sha256" in _REQUIRED["copy_file"]
    assert _REQUIRED["empty_recycle_bin"] == ("emptied", "hresult", "note")
