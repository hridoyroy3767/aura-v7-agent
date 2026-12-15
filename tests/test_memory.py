import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest
from myagent.errors import AuraError, Code
from myagent.memory.manager import MemoryManager
from myagent.storage.db import Store, Vault


def test_memory_crud_and_soft_delete_excludes_deleted_records(tmp_path):
    store = Store(tmp_path / "memory.db", vault=Vault(b"m" * 32))
    manager = MemoryManager(store)
    first = manager.remember("Prefers Bangla answers", kind="preference", consent=True)
    second = manager.remember("Working on AURA", kind="project", consent=True)
    assert first != second
    saved = store.get_memory(first)
    assert saved["provenance"] == "user_explicit" and saved["consent_at"] is not None
    store.conn.execute("PRAGMA wal_checkpoint(FULL)")
    raw = (tmp_path / "memory.db").read_bytes()
    assert b"Prefers Bangla answers" not in raw and b"Working on AURA" not in raw
    assert manager.search("Bangla")[0]["id"] == first
    assert manager.edit(first, "Prefers concise Bangla", kind="preference", consent=True)
    assert manager.search("concise")[0]["id"] == first
    assert manager.forget(first, consent=True) is True
    assert manager.forget(first, consent=True) is False
    assert all(row["id"] != first for row in manager.list())
    assert manager.search("concise") == []
    assert manager.list()[0]["id"] == second
    store.close()


def test_memory_context_requires_per_request_consent_and_active_selected_ids(tmp_path):
    store = Store(tmp_path / "memory.db", vault=Vault(b"m" * 32))
    manager = MemoryManager(store)
    first = manager.remember("Preferred name is Rafi", consent=True)
    second = manager.remember("Use Bengali", kind="preference", consent=True)
    with pytest.raises(AuraError) as denied:
        manager.select_for_context([first], consent=False)
    assert denied.value.code is Code.E_POLICY_DENY
    with pytest.raises(AuraError):
        manager.select_for_context([first, first], consent=True)
    with pytest.raises(AuraError):
        manager.select_for_context([first, "missing"], consent=True)
    selected = manager.select_for_context([first, second], consent=True)
    assert [item["id"] for item in selected] == [first, second]
    assert all(item["provenance"] == "user_explicit" for item in selected)
    manager.forget(first, consent=True)
    with pytest.raises(AuraError):
        manager.select_for_context([first], consent=True)
    store.close()


def test_memory_write_requires_explicit_consent(tmp_path):
    store = Store(tmp_path / "memory.db", vault=Vault(b"m" * 32))
    manager = MemoryManager(store)
    with pytest.raises(AuraError) as err:
        manager.remember("save this", consent=False)
    assert err.value.code is Code.E_POLICY_DENY
    assert manager.list() == []
    store.close()


def test_memory_rejects_empty_overlong_and_unknown_kind(tmp_path):
    store = Store(tmp_path / "memory.db", vault=Vault(b"m" * 32))
    manager = MemoryManager(store, max_chars=12)
    with pytest.raises(ValueError):
        manager.remember("  ", consent=True)
    with pytest.raises(ValueError):
        manager.remember("x" * 13, consent=True)
    with pytest.raises(ValueError):
        manager.remember("text", kind="secret-instruction", consent=True)
    assert manager.list() == []
    store.close()


def test_memory_search_escapes_like_wildcards(tmp_path):
    store = Store(tmp_path / "memory.db", vault=Vault(b"m" * 32))
    manager = MemoryManager(store)
    manager.remember("literal % sign in a filename", consent=True)
    manager.remember("another entry", consent=True)
    assert len(manager.search("%")) == 1
    assert manager.search("_") == []
    store.close()
