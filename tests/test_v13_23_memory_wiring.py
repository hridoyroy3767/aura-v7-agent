"""v13.23 — Memory page wired to the runtime store: explicit list/search
limits flow MemoryManage -> MemoryManager -> Store (clamped at 300), and a
bad limit falls back to the default instead of breaking the page."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.memory.manager import MemoryManager
from myagent.runtime import Runtime
from myagent.storage.db import Store, Vault


def _manager(tmp_path):
    store = Store(tmp_path / "memory.db", vault=Vault(b"m" * 32))
    return store, MemoryManager(store)


def _runtime_with(manager) -> Runtime:
    rt = Runtime.__new__(Runtime)  # handle_memory_manage only needs memory_manager
    rt.memory_manager = manager
    return rt


def test_memory_manage_list_limit_passthrough(tmp_path):
    store, manager = _manager(tmp_path)
    for i in range(5):
        manager.remember(f"fact number {i}", consent=True)
    rt = _runtime_with(manager)
    assert len(rt.handle_memory_manage({"action": "list", "limit": 2})["items"]) == 2
    assert len(rt.handle_memory_manage({"action": "list", "limit": 300})["items"]) == 5
    # no limit / bad limit -> default 50 behaviour, never an exception
    assert len(rt.handle_memory_manage({"action": "list"})["items"]) == 5
    assert len(rt.handle_memory_manage({"action": "list", "limit": "abc"})["items"]) == 5
    store.close()


def test_memory_manage_search_limit_passthrough(tmp_path):
    store, manager = _manager(tmp_path)
    for i in range(4):
        manager.remember(f"banana smoothie {i}", consent=True)
    manager.remember("apple juice", consent=True)
    rt = _runtime_with(manager)
    hits = rt.handle_memory_manage({"action": "search", "query": "banana", "limit": 2})["items"]
    assert len(hits) == 2
    assert all("banana" in h["text"] for h in hits)
    hits = rt.handle_memory_manage({"action": "search", "query": "banana"})["items"]
    assert len(hits) == 4
    store.close()


def test_list_limit_clamp_lifted_beyond_the_old_100(tmp_path):
    store, manager = _manager(tmp_path)
    for i in range(105):
        manager.remember(f"distinct memory {i}", consent=True)
    # the pre-v13.23 clamp silently capped the page at 100 of 105
    assert len(manager.list(limit=300)) == 105
    assert len(store.list_memories(limit=300)) == 105
    assert len(manager.list(limit=99999)) == 105  # clamped, not an error
    assert len(manager.list(limit=3)) == 3
    store.close()


def test_ipc_contract_accepts_memory_manage_limit():
    """The runtime rejects unknown payload fields (api/ipc.py) — `limit` must
    be in the generated contract or the page's list/search calls fail live
    while every sandbox test stays green."""
    from myagent.api.ipc import IpcError, require_payload_fields
    import pytest as _pytest

    require_payload_fields("MemoryManage", {"action": "list", "limit": 300})
    require_payload_fields("MemoryManage", {"action": "search", "query": "x", "limit": 40})
    with _pytest.raises(IpcError):
        require_payload_fields("MemoryManage", {"action": "list", "limit": "300"})
    with _pytest.raises(IpcError):
        require_payload_fields("MemoryManage", {"action": "list", "bogus_field": 1})
