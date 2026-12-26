"""v13.25.11 — documentation truth pins (P1 §7/§8).

The docs are part of the product surface: if README/STATUS drift from the
code (stale counts, fake approval scope, claimed-but-unrun Windows tests),
the next audit starts by distrusting everything. These pins keep the
load-bearing claims honest:

- one version everywhere (package.json == STATUS header == runtime);
- test counts match the last full gate run (pytest 1012 + vitest 267);
- the permission scope described in prose matches the generated contract;
- Windows integration is documented as PENDING, never as passed.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "13.25.12"


def test_single_version_everywhere():
    pkg = json.loads((ROOT / "apps/desktop/package.json").read_text())
    assert pkg["version"] == VERSION
    assert f"v{VERSION}" in (ROOT / "STATUS.md").read_text().splitlines()[2]
    assert f'__version__ = "{VERSION}"' in \
        (ROOT / "runtime/myagent/__init__.py").read_text()
    assert f'version = "{VERSION}"' in \
        (ROOT / "apps/desktop/src-tauri/Cargo.toml").read_text()


def test_counts_in_docs_match_last_full_gate():
    readme = (ROOT / "README.md").read_text()
    status = (ROOT / "STATUS.md").read_text()
    assert "1012 passing + 20" in readme
    assert "1012 pytest passed, 20 skipped" in status
    assert "267 vitest tests / 34 files" in status
    assert "pytest 1012 passed / 20 skipped, vitest 267 passed" in readme


def test_permission_scope_prose_matches_contract():
    matrix = (ROOT / "contracts/permission_matrix.md").read_text()
    for verb in ("move_file", "rename_file", "copy_file", "zip_folder",
                 "trash", "send_message", "submit_form",
                 "empty_recycle_bin", "shutdown_pc"):
        assert verb in matrix
    readme = (ROOT / "README.md").read_text()
    assert "Nine actions" in readme
    status = (ROOT / "STATUS.md").read_text()
    assert "73 ALLOW / 9 CONFIRM / 1 DENY" in status


def test_windows_integration_documented_as_pending_not_passed():
    readme = (ROOT / "README.md").read_text()
    assert "test_window_activation_win11.py" in readme
    assert "pending" in readme.lower()
    assert "No result from" in readme and "is claimed for v13.25.12" in readme


def test_no_hardcoded_fake_tool_count_remains():
    shim = (ROOT / "apps/desktop/src/gen1/lib/shim.ts").read_text()
    assert "available: 46" not in shim and "registered: 46" not in shim
    assert "agent_rss_mb: 0" not in shim
    # the old blanket vector-off claim is gone too
    assert "Vector index is not enabled in this version" not in shim
