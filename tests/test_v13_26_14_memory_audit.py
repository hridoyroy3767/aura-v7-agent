"""v13.26.14 — Memory A-to-Z audit fixes.

Audit verdict: the chain was sound (fresh prefs per turn, categories gate
inside extraction, save-time prune, hybrid search, consent-gated manual
CRUD) with three real gaps, fixed here:
  1. Card numbers slipped the secret guard even though the Settings hint
     promises they are never stored (no pattern matched them).
  2. edit() had no secret check — a stored fact could be edited INTO a
     secret, bypassing remember()/store_automatic().
  3. Retention pruning ran only when prefs were saved; rows aging past the
     limit sat forever until the next save. prune_on_boot() now enforces
     the same rule at startup (called from Runtime init).
"""
from __future__ import annotations

import time

import pytest

from myagent.errors import AuraError
from myagent.memory.manager import (MemoryManager, looks_like_secret,
                                    prune_on_boot, save_memory_prefs)
from myagent.storage.db import Store


@pytest.fixture()
def manager(tmp_path):
    store = Store(tmp_path / "mem.db")
    return MemoryManager(store), store


# ── card-number guard ───────────────────────────────────────────────────────
@pytest.mark.parametrize("text", [
    "কার্ড নম্বর 4111 1111 1111 1111 লিখে রাখো",
    "4111111111111111",
    "378282246310005",
    "my visa is 5500-0055-5555-5559",
    "card ending 1234 is 6011111111111117",
])
def test_card_numbers_look_like_secrets(text):
    assert looks_like_secret(text)


@pytest.mark.parametrize("text", [
    "আমার ফোন 01712345678",                    # 11-digit BD mobile: allowed
    "order 4821 shipped yesterday",
    "আমি ২০২৬ সালে ঢাকায় গিয়েছিলাম",          # Bangla digits, short
    "আমার বয়স ২৫ বছর",
])
def test_ordinary_numbers_stay_allowed(text):
    assert not looks_like_secret(text)


def test_existing_secret_patterns_still_block():
    assert looks_like_secret("api key is abc123")
    assert looks_like_secret("password: hunter2")


def test_remember_and_automatic_refuse_cards(manager):
    mgr, _store = manager
    with pytest.raises(AuraError):
        mgr.remember("কার্ড 4111 1111 1111 1111", consent=True)
    with pytest.raises(AuraError):
        mgr.store_automatic("কার্ড 4111 1111 1111 1111")


# ── edit() must not smuggle secrets ─────────────────────────────────────────
def test_edit_refuses_secret_text(manager):
    mgr, _store = manager
    mid = mgr.remember("favorite tea is green tea", consent=True)
    with pytest.raises(AuraError):
        mgr.edit(mid, "password is hunter2", consent=True)
    with pytest.raises(AuraError):
        mgr.edit(mid, "card 4111 1111 1111 1111", consent=True)
    assert mgr.edit(mid, "favorite tea is ginger tea", consent=True) is True
    assert mgr.store.get_memory(mid)["text"] == "favorite tea is ginger tea"


# ── retention enforced at startup, not only on save ─────────────────────────
def _backdate(store, memory_id: str, days: int) -> None:
    store.conn.execute("UPDATE memories SET created_at=? WHERE id=?",
                       (time.time() - days * 86400, memory_id))
    store.conn.commit()


def test_prune_on_boot_enforces_retention(tmp_path):
    store = Store(tmp_path / "boot.db")
    mgr = MemoryManager(store)
    save_memory_prefs(store, {"retention_days": 30})   # set BEFORE rows exist
    old_id = mgr.remember("old fact about monsoon trips", consent=True)
    new_id = mgr.remember("fresh fact about winter rains", consent=True)
    _backdate(store, old_id, 40)
    assert prune_on_boot(store) == 1                   # only the 40-day row goes
    remaining = {m["id"] for m in mgr.list(limit=50)}
    assert new_id in remaining and old_id not in remaining


def test_prune_on_boot_zero_retention_keeps_everything(tmp_path):
    store = Store(tmp_path / "boot0.db")
    mgr = MemoryManager(store)
    old_id = mgr.remember("ancient fact about old Dhaka", consent=True)
    _backdate(store, old_id, 4000)
    assert prune_on_boot(store) == 0                   # 0 = keep forever
    assert mgr.store.get_memory(old_id) is not None
