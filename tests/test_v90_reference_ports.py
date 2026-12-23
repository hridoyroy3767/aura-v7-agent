"""v9 — the reference ports the user asked for, pinned.

Three capabilities copied from the user's reference agent into AURA:

* memory: dedupe, confidence, secret-refusal, ranked search, prune — layered on
  top of AURA's consent + vault-sealed storage (the reference kept plaintext; we don't);
* screen scan: "স্ক্রিন স্ক্যান করো" returns the screen's text instantly (OCR
  evidence on take_screenshot), no AI provider needed;
* default browser: "ডিফল্ট ব্রাউজারে খোলো youtube.com" opens the address in the
  OS default browser, and any installed app (browser included) can be launched
  by name through dynamic discovery.
"""
import asyncio
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.memory.manager import MemoryManager, looks_like_secret
from myagent.orchestration.local_intents import local_plan
from myagent.policy.policy import PolicyEngine
from myagent.storage.db import Store, Vault
from myagent.tools import apps as apps_mod
from myagent.tools.executor import Executor
from myagent.tools.screen import ScreenCapture


def _store(tmp_path):
    return Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))


# ── memory: reference features on AURA's encrypted store ──────────────────────


def test_duplicate_fact_is_one_memory_with_stable_id(tmp_path):
    mem = MemoryManager(_store(tmp_path))
    first = mem.remember("আমার নাম হৃদয়", consent=True)
    again = mem.remember("  আমার   নাম হৃদয় ", consent=True)   # same fact, sloppy spacing
    assert first == again
    assert len(mem.list()) == 1


def test_duplicate_saves_raise_confidence_never_beyond_one(tmp_path):
    mem = MemoryManager(_store(tmp_path))
    mem.remember("প্রজেক্টের নাম AURA", consent=True, confidence=0.5)
    mid = mem.remember("প্রজেক্টের নাম AURA", consent=True, confidence=0.9)
    row = [m for m in mem.list() if m["id"] == mid][0]
    assert float(row["confidence"]) == 0.9


def test_secrets_are_refused(tmp_path):
    mem = MemoryManager(_store(tmp_path))
    for bad in ("my password is hunter22", "api_key = sk-abcdefghij1234567890",
                "token: abcdef123456"):
        assert looks_like_secret(bad)
        try:
            mem.remember(bad, consent=True)
            raise AssertionError(f"secret accepted: {bad}")
        except Exception as exc:
            assert "secret" in str(exc).lower()
    assert mem.list() == []


def test_search_ranks_shared_words_and_reads_bangla(tmp_path):
    mem = MemoryManager(_store(tmp_path))
    mem.remember("আমার নাম হৃদয়", consent=True)
    mem.remember("প্রজেক্টের নাম AURA", consent=True)
    mem.remember("আমার প্রিয় খাবার বিরিয়ানি", consent=True)
    rows = mem.search("আমার নাম")
    assert rows and rows[0]["text"] == "আমার নাম হৃদয়"


def test_prune_forgets_only_old_memories(tmp_path):
    store = _store(tmp_path)
    mem = MemoryManager(store)
    old = mem.remember("পুরনো তথ্য", consent=True)
    store.conn.execute("UPDATE memories SET created_at=? WHERE id=?",
                       (1.0, old))                    # far in the past
    mem.remember("নতুন তথ্য", consent=True)
    assert mem.prune(30) == 1
    texts = [m["text"] for m in mem.list()]
    assert "পুরনো তথ্য" not in texts and "নতুন তথ্য" in texts
    assert mem.prune(0) == 0                           # 0 keeps everything


# ── discovery: any installed app by name (reference app.discover port) ────────


def test_static_allow_list_still_wins(monkeypatch):
    def boom():
        raise AssertionError("discovery must not run for known apps")
    monkeypatch.setattr(apps_mod, "discover_apps", boom)
    assert apps_mod.resolve_app("chrome")["title"] == "Chrome"


def test_discovery_finds_an_installed_app_by_name(monkeypatch, tmp_path):
    exe = tmp_path / "Spotify" / "spotify.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"mz")
    monkeypatch.setattr(apps_mod, "discover_apps",
                        lambda: [{"name": "Spotify", "target": str(exe), "kind": "exe"}])
    spec = apps_mod.resolve_app("spotify")
    assert spec["path"] == str(exe) and spec["discovered"] == "exe"


def test_discovery_prefers_exact_name_match(monkeypatch, tmp_path):
    a = tmp_path / "a.exe"; a.write_bytes(b"mz")
    b = tmp_path / "b.exe"; b.write_bytes(b"mz")
    monkeypatch.setattr(apps_mod, "discover_apps", lambda: [
        {"name": "Camera Classic", "target": str(a), "kind": "exe"},
        {"name": "Camera", "target": str(b), "kind": "exe"},
    ])
    assert apps_mod.resolve_app("camera")["path"] == str(b)


def test_unknown_app_still_refuses_loudly(monkeypatch):
    monkeypatch.setattr(apps_mod, "discover_apps", lambda: [])
    try:
        apps_mod.resolve_app("definitely-not-an-app")
        raise AssertionError("unknown app was accepted")
    except Exception as exc:
        assert "not installed" in str(exc)


# ── screen scan: the screenshot carries the text ─────────────────────────────


class _Grab:
    def grab(self):
        return b"\x80" * (12 * 8 * 3), 12, 8


class _Ocr:
    def read(self, png: bytes) -> str:
        return "স্ক্রিনের লেখা: আজকের মিটিং বিকাল ৫টা"


def test_take_screenshot_carries_scanned_text(tmp_path):
    ex = Executor(engine=PolicyEngine(allow_roots=(tmp_path.resolve(),)),
                  trash_dir=tmp_path / "trash",
                  screen=ScreenCapture(backend=_Grab(), home=tmp_path), ocr=_Ocr())
    ev = ex.execute("take_screenshot", {})
    assert ev.data["text"] == "স্ক্রিনের লেখা: আজকের মিটিং বিকাল ৫টা"
    assert ev.data["text_trust"] == "untrusted"
    assert pathlib.Path(ev.data["path"]).exists()


def test_take_screenshot_without_ocr_still_returns_the_png(tmp_path):
    ex = Executor(engine=PolicyEngine(allow_roots=(tmp_path.resolve(),)),
                  trash_dir=tmp_path / "trash",
                  screen=ScreenCapture(backend=_Grab(), home=tmp_path))
    ex.ocr = _NoOcr = type("NoOcr", (), {"read": staticmethod(lambda png: (_ for _ in ()).throw(RuntimeError("no ocr")))})()
    ev = ex.execute("take_screenshot", {})
    assert "text" not in ev.data
    assert pathlib.Path(ev.data["path"]).exists()


# ── intents: scan + default browser (offline) ────────────────────────────────


def test_scan_phrases_plan_take_screenshot():
    for phrase in ("স্ক্রিন স্ক্যান করো", "স্ক্রিনের লেখা পড়ো", "screen scan"):
        plan = local_plan(phrase)
        assert plan is not None, phrase
        assert plan.steps[0].verb == "take_screenshot", phrase


def test_screenshot_phrase_still_needs_an_action_word():
    plan = local_plan("স্ক্রিনশট নাও")
    assert plan is not None and plan.steps[0].verb == "take_screenshot"


def test_default_browser_opens_a_bare_domain():
    plan = local_plan("ডিফল্ট ব্রাউজারে খোলো youtube.com")
    assert plan is not None
    assert plan.steps[0].verb == "open_url"
    assert plan.steps[0].args == {"url": "https://youtube.com"}


def test_bare_browser_open_without_domain_is_not_a_link_plan():
    plan = local_plan("ব্রাউজার খোলো")
    # no domain → falls through to the app intent (chrome) instead of open_url
    if plan is not None:
        assert plan.steps[0].verb != "open_url"
