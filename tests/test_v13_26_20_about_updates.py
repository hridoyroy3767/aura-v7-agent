"""v13.26.20 — About & updates: every claim on the card is now true.

The audit found two claims the code did not keep:
- "(databases are migrated (with a backup) on first launch)" — migrations
  ran, but nothing ever wrote a backup. Store.migrate() now takes an
  online-backup copy (<db>.pre-v<SCHEMA_VERSION>.bak) before the first
  pending migration applies; a fresh database has nothing to protect.
- "Third-party notices are shipped as THIRD_PARTY_NOTICES.md … PRIVACY.md"
  — the files existed in the repo but were never bundled into the
  installer (tauri.conf resources carried only the runtime exe).

Pins: backup behavior on a real legacy-shaped database (fixture pattern
from test_session.py), plus source pins for the bundling, the probed
desktop-host facts, and the github-only host URL opener.
"""
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.storage.db import MIGRATIONS, SCHEMA_VERSION, Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _legacy_db(path: Path) -> None:
    db = sqlite3.connect(path)
    db.executescript(MIGRATIONS[0])
    db.execute("CREATE TABLE schema_meta(k TEXT PRIMARY KEY,v INTEGER)")
    db.execute("INSERT INTO schema_meta(k,v) VALUES('version',1)")
    db.execute("INSERT INTO sessions(id,title,created_at) VALUES('s_marker','keep-me',?)",
               (time.time(),))
    db.commit()
    db.close()


def test_existing_database_is_backed_up_before_migration(tmp_path):
    path = tmp_path / "aura.db"
    _legacy_db(path)
    store = Store(path)
    assert store.version() == SCHEMA_VERSION
    store.close()

    bak = path.with_name(f"{path.name}.pre-v{SCHEMA_VERSION}.bak")
    assert bak.exists(), "pre-migration backup must sit beside the database"
    bconn = sqlite3.connect(bak)
    try:
        titles = [r[0] for r in bconn.execute("SELECT title FROM sessions")]
        version = bconn.execute(
            "SELECT v FROM schema_meta WHERE k='version'").fetchone()[0]
    finally:
        bconn.close()
    assert titles == ["keep-me"], "backup holds the pre-upgrade data"
    assert version == 1, "backup is the OLD version, taken before migrating"


def test_fresh_database_gets_no_backup(tmp_path):
    path = tmp_path / "fresh.db"
    store = Store(path)
    assert store.version() == SCHEMA_VERSION
    store.close()
    assert not list(tmp_path.glob("*.bak"))


def test_current_database_reopen_makes_no_backup(tmp_path):
    path = tmp_path / "aura.db"
    _legacy_db(path)
    Store(path).close()
    bak = path.with_name(f"{path.name}.pre-v{SCHEMA_VERSION}.bak")
    assert bak.exists()
    mtime = bak.stat().st_mtime_ns
    Store(path).close()  # already current — must not touch the backup
    assert bak.stat().st_mtime_ns == mtime


def test_db_source_takes_backup_before_applying_migrations():
    src = (ROOT / "runtime/myagent/storage/db.py").read_text(encoding="utf-8")
    assert "_backup_before_migrate" in src
    assert ".backup(dest)" in src
    assert "pre-v{SCHEMA_VERSION}.bak" in src
    # the call sits before the migration loop, guarded by the version check
    assert src.index("if cur < SCHEMA_VERSION:") < src.index("for i, script in enumerate")


def test_installer_bundles_both_documents():
    conf = (ROOT / "apps/desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8")
    assert '"../../../THIRD_PARTY_NOTICES.md": "THIRD_PARTY_NOTICES.md"' in conf
    assert '"../../../PRIVACY.md": "PRIVACY.md"' in conf
    assert (ROOT / "THIRD_PARTY_NOTICES.md").exists()
    assert (ROOT / "PRIVACY.md").exists()


def test_host_url_opener_is_github_https_only():
    bridge = (ROOT / "apps/desktop/src-tauri/src/bridge.rs").read_text(encoding="utf-8")
    assert "pub fn open_url" in bridge
    assert 'starts_with("https://github.com/")' in bridge
    lib = (ROOT / "apps/desktop/src-tauri/src/lib.rs").read_text(encoding="utf-8")
    assert "bridge::open_url," in lib
