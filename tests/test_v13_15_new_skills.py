"""v13.15 — the user's "add all 14" round (2026-12-25).

New verbs: search_files, get_clipboard, set_clipboard, list_windows, lock_pc,
calculate, set_reminder, read_image_file, rename_file, copy_file, move_file,
zip_folder, unzip_archive, read_document, search_browser, browser_key,
play_media (+ voice-enable for write_file/read_file/remember/forget).

Standing rules pinned here:
  * 72 verbs total; ZERO need approval; only run_shell is DENY (R5).
  * Voice list: 28 -> 42 (v13.15) -> 74 (v13.16: EVERY ALLOW verb rides
    voice by the user's directive; run_shell R5/DENY is never declared).
  * New path verbs sit under the same filesystem allow-list guard as
    read_file/write_file/trash.
  * Missing backends fail LOUDLY (no fake clipboard text, no fake lock, no
    fake reminder) — the honesty rule never bends for convenience verbs.
  * File operations refuse to overwrite; zip entries escaping the
    destination are refused (zip-slip).
  * Reminders fire exactly once and surface through the runtime's
    _collect_due_reminders (the frontend prefixes them ⏰).
  * Local chat intents (offline): lock, calculate, reminder, window list,
    clipboard read, find-file — each demanding its explicit keyword, and
    "unlock" must never lock anything.
"""
from __future__ import annotations

import json
import pathlib
import sys
import types
import zipfile

import pytest

from myagent.errors import ToolFailed
from myagent.orchestration.local_intents import local_plan
from myagent.policy.policy import PolicyEngine, Verdict
from myagent.storage.db import ReminderStore, Store
from myagent.tools import executor as ex_mod
from myagent.tools.executor import Executor

ROOT = pathlib.Path(__file__).resolve().parent.parent
WIN32 = sys.platform == "win32"


def _ex(tmp_path: pathlib.Path) -> Executor:
    ex = Executor()
    store = Store(tmp_path / "aura.db")
    ex.reminders = ReminderStore(store)
    return ex


# ── contracts / registry parity ─────────────────────────────────────────────

NEW_VERBS = {
    "search_files", "get_clipboard", "set_clipboard", "list_windows",
    "lock_pc", "calculate", "set_reminder", "read_image_file", "rename_file",
    "copy_file", "move_file", "zip_folder", "unzip_archive", "read_document",
    "search_browser", "browser_key", "play_media",
    # v13.15.1 — the tail of the 14: recycle bin + timed shutdown (chat-only)
    "empty_recycle_bin", "shutdown_pc", "cancel_shutdown",
}


def test_registry_growth_and_smart_approval_scope():
    reg = PolicyEngine().registry
    assert len(reg) == 87  # v13.26.26: +2 field verbs
    assert NEW_VERBS <= set(reg)
    # v13.25.10 supersedes the v13.25.3 five-verb "smart" scope: the five
    # high-impact verbs PLUS the four data-moving file verbs park.
    assert sorted(v for v, s in reg.items() if s["requiresApproval"]) == [
        "copy_file", "empty_recycle_bin", "move_file", "rename_file",
        "send_message", "shutdown_pc", "submit_form", "trash", "zip_folder"]
    assert [v for v, s in reg.items() if s["verdict"] == "DENY"] == ["run_shell"]


def test_voice_list_covers_every_allow_verb():
    raw = json.load(open(ROOT / "apps/desktop/src/lib/voice-tools.json", encoding="utf-8"))
    names = raw if isinstance(raw, list) else raw["tools"]
    names = [t["name"] if isinstance(t, dict) else t for t in names]
    assert len(names) == 86 and len(set(names)) == 86   # v13.16: all ALLOW verbs; +1/+2/+3/+2 by v13.20; v13.26.26: +2
    assert "run_shell" not in names                     # R5 DENY — never declared
    for joined in ("write_file", "read_file", "remember_memory", "forget_memory",
                   "search_files", "get_clipboard", "set_clipboard", "calculate",
                   "list_windows", "lock_pc", "play_media", "search_browser",
                   "set_reminder", "read_image_file",
                   "empty_recycle_bin", "shutdown_pc", "cancel_shutdown",
                   "rename_file", "trash", "send_message", "read_document"):
        assert joined in names, joined


def test_desktop_registry_72_no_other_category():
    desk = json.load(open(ROOT / "apps/desktop/src/lib/tool-registry.json", encoding="utf-8"))
    assert len(desk) == 87  # v13.26.26: +2 field verbs
    cats = {t["category"] for t in desk}
    assert "Other" not in cats
    assert NEW_VERBS <= {t["verb"] for t in desk}


# ── policy: the new path verbs obey the allow-list guard ────────────────────

def test_new_file_verbs_guarded_by_allow_roots(tmp_path):
    eng = PolicyEngine(allow_roots=(tmp_path,))
    inside = str(tmp_path / "doc.pdf")
    outside = "/etc/passwd"
    # v13.25.10: inside the roots, the read verbs stay instant ALLOW while
    # rename/copy/move/zip park for approval (CONFIRM) — allow-list guard
    # still runs first either way (outside-roots DENY below is unchanged).
    for verb, args, want in (
        ("read_document", {"path": inside}, Verdict.ALLOW),
        ("read_image_file", {"path": inside}, Verdict.ALLOW),
        ("rename_file", {"path": inside, "new_name": "x.pdf"}, Verdict.CONFIRM),
        ("copy_file", {"path": inside, "dest": str(tmp_path / "b.pdf")}, Verdict.CONFIRM),
        ("move_file", {"path": inside, "dest": str(tmp_path / "b.pdf")}, Verdict.CONFIRM),
        ("zip_folder", {"path": str(tmp_path)}, Verdict.CONFIRM),
        ("unzip_archive", {"path": inside}, Verdict.ALLOW),
    ):
        d = eng.decide(verb, args)
        assert d.verdict is want, (verb, d.reason)
    for verb, args in (
        ("read_document", {"path": outside}),
        ("read_image_file", {"path": outside}),
        ("rename_file", {"path": outside, "new_name": "x"}),
        ("zip_folder", {"path": outside}),
    ):
        d = eng.decide(verb, args)
        assert d.verdict is Verdict.DENY, (verb, d.verdict)


def test_schema_guards_new_verbs():
    eng = PolicyEngine()
    assert eng.decide("browser_key", {"action": "explode"}).verdict is Verdict.DENY
    assert eng.decide("browser_key", {"action": "reload"}).allowed
    assert eng.decide("set_reminder", {"text": "x", "at": "25:99"}).verdict is Verdict.DENY
    assert eng.decide("set_reminder", {"text": "x", "at": "09:30"}).allowed
    assert eng.decide("calculate", {"expression": "1+1"}).allowed
    assert eng.decide("calculate", {}).verdict is Verdict.DENY


# ── calculate ────────────────────────────────────────────────────────────────

def test_calculate_happy_paths(tmp_path):
    ex = _ex(tmp_path)
    assert ex_mod._calculate(ex, {"expression": "45*12"})["result"] == 540
    assert ex_mod._calculate(ex, {"expression": "(3+4)/2"})["result"] == 3.5
    assert ex_mod._calculate(ex, {"expression": "2**10"})["result"] == 1024
    assert ex_mod._calculate(ex, {"expression": "100/4"})["result"] == 25


def test_calculate_refuses_anything_but_arithmetic(tmp_path):
    ex = _ex(tmp_path)
    for bad in ("__import__('os')", "open('x')", "x + 1", "'text'", "1; 2",
                "[1,2][0]", "abs(-5)"):
        with pytest.raises(ToolFailed):
            ex_mod._calculate(ex, {"expression": bad})


def test_calculate_math_errors_are_honest_failures(tmp_path):
    ex = _ex(tmp_path)
    with pytest.raises(ToolFailed):
        ex_mod._calculate(ex, {"expression": "1/0"})


# ── reminders ────────────────────────────────────────────────────────────────

def test_reminder_store_fires_exactly_once(tmp_path):
    store = ReminderStore(Store(tmp_path / "r.db"))
    import time
    store.add("drink water", time.time() - 5)
    store.add("future thing", time.time() + 3600)
    assert store.due() == ["drink water"]
    assert store.due() == []          # delivered once, never twice
    assert store.pending() == 1


def test_set_reminder_handler_minutes_and_clock(tmp_path):
    ex = _ex(tmp_path)
    out = ex_mod._set_reminder(ex, {"text": "stretch", "in_minutes": 5})
    assert out["text"] == "stretch" and out["pending"] == 1
    past = ex_mod._set_reminder(ex, {"text": "early", "at": "00:01"})
    assert "early" in past["text"]    # a past clock time rolls to tomorrow


def test_set_reminder_without_store_fails_loudly():
    ex = Executor()
    assert ex.reminders is None
    with pytest.raises(ToolFailed):
        ex_mod._set_reminder(ex, {"text": "x", "in_minutes": 1})


def test_runtime_collects_due_reminders(tmp_path):
    from myagent.runtime import Runtime
    store = ReminderStore(Store(tmp_path / "rt.db"))
    import time
    store.add("call bank", time.time() - 1)
    rt = Runtime.__new__(Runtime)
    rt.executor = types.SimpleNamespace(reminders=store)
    assert rt._collect_due_reminders() == ["call bank"]
    assert rt._collect_due_reminders() == []


# ── file operations ──────────────────────────────────────────────────────────

def test_rename_copy_move_and_overwrite_refusals(tmp_path):
    ex = _ex(tmp_path)
    src = tmp_path / "a.txt"
    src.write_text("hello", encoding="utf-8")

    out = ex_mod._rename_file(ex, {"path": str(src), "new_name": "b.txt"})
    assert out["to"].endswith("b.txt") and not src.exists()

    (tmp_path / "c.txt").write_text("other", encoding="utf-8")
    with pytest.raises(ToolFailed):     # never overwrite
        ex_mod._rename_file(ex, {"path": str(tmp_path / "b.txt"), "new_name": "c.txt"})

    (tmp_path / "sub").mkdir()
    out = ex_mod._copy_file(ex, {"path": str(tmp_path / "b.txt"),
                                 "dest": str(tmp_path / "sub")})
    assert out["to"].endswith("b.txt") and out["bytes"] == 5 and out["sha256"]
    with pytest.raises(ToolFailed):
        ex_mod._copy_file(ex, {"path": str(tmp_path / "b.txt"),
                               "dest": str(tmp_path / "c.txt")})

    (tmp_path / "sub2").mkdir()
    out = ex_mod._move_file(ex, {"path": str(tmp_path / "b.txt"),
                                 "dest": str(tmp_path / "sub2")})
    assert out["to"].endswith("b.txt") and not (tmp_path / "b.txt").exists()

    with pytest.raises(ToolFailed):     # new_name is a NAME, not a path
        ex_mod._rename_file(ex, {"path": str(tmp_path / "c.txt"), "new_name": "../evil.txt"})


def test_zip_roundtrip_and_zip_slip_refusal(tmp_path):
    ex = _ex(tmp_path)
    folder = tmp_path / "photos"
    folder.mkdir()
    (folder / "1.txt").write_text("one", encoding="utf-8")
    (folder / "sub").mkdir()
    (folder / "sub" / "2.txt").write_text("two", encoding="utf-8")

    out = ex_mod._zip_folder(ex, {"path": str(folder)})
    assert out["files"] == 2 and pathlib.Path(out["archive"]).is_file()
    with pytest.raises(ToolFailed):     # refuse to overwrite the archive
        ex_mod._zip_folder(ex, {"path": str(folder)})

    dest = tmp_path / "out"
    out = ex_mod._unzip_archive(ex, {"path": out["archive"], "dest": str(dest)})
    assert out["files"] == 2
    assert (dest / "sub" / "2.txt").read_text(encoding="utf-8") == "two"

    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../escape.txt", "boom")
    with pytest.raises(ToolFailed):
        ex_mod._unzip_archive(ex, {"path": str(evil), "dest": str(tmp_path / "eout")})
    assert not (tmp_path / "escape.txt").exists()


def test_search_files_finds_by_partial_name(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(parents=True)
    (docs / "report.pdf").write_bytes(b"%PDF")
    (docs / "photo.png").write_bytes(b"png")
    ex = _ex(tmp_path)
    ex.engine = PolicyEngine(allow_roots=(docs,))   # v13.16.2: searches the policy roots
    out = ex_mod._search_files(ex, {"query": "report"})
    assert out["count"] == 1 and out["matches"][0]["path"].endswith("report.pdf")
    out = ex_mod._search_files(ex, {"query": "report pdf"})   # dot-stripped form
    assert out["count"] >= 1
    out = ex_mod._search_files(ex, {"query": "no-such-thing"})
    assert out["count"] == 0


# ── documents & images ───────────────────────────────────────────────────────

def test_read_document_pdf_docx_xlsx(tmp_path):
    ex = _ex(tmp_path)
    fitz = pytest.importorskip("fitz")
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "invoice total 550 taka")
    pdf = tmp_path / "bill.pdf"
    doc.save(str(pdf))
    doc.close()
    out = ex_mod._read_document(ex, {"path": str(pdf)})
    assert out["format"] == "PDF" and "550" in out["text"]

    docx = pytest.importorskip("docx")
    d = docx.Document()
    d.add_paragraph("hello document world")
    word = tmp_path / "note.docx"
    d.save(str(word))
    out = ex_mod._read_document(ex, {"path": str(word)})
    assert out["format"] == "Word" and "hello document world" in out["text"]

    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["rent", 12000])
    sheet = tmp_path / "rent.xlsx"
    wb.save(str(sheet))
    out = ex_mod._read_document(ex, {"path": str(sheet)})
    assert out["format"] == "Excel" and "12000" in out["text"]

    with pytest.raises(ToolFailed):
        ex_mod._read_document(ex, {"path": str(tmp_path / "x.txt")})


class _FakeRouter:
    def describe_image(self, png, prompt):
        return "BILL\nTotal: 550 taka"


def test_read_image_file_reads_and_fails_honestly(tmp_path):
    ex = _ex(tmp_path)
    img = tmp_path / "bill.png"
    img.write_bytes(b"\x89PNG fake")
    with pytest.raises(ToolFailed):     # no provider configured → loud
        ex_mod._read_image_file(ex, {"path": str(img)})
    ex.router = _FakeRouter()
    out = ex_mod._read_image_file(ex, {"path": str(img), "question": "total?"})
    assert "550" in out["description"]
    txt = tmp_path / "a.txt"
    txt.write_text("nope", encoding="utf-8")
    with pytest.raises(ToolFailed):     # not an image extension
        ex_mod._read_image_file(ex, {"path": str(txt)})


# ── browser & media ──────────────────────────────────────────────────────────

class _FakeLauncher:
    def __init__(self):
        self.uris: list[str] = []
        self.files: list[str] = []

    def start_uri(self, uri):
        self.uris.append(uri)
        return {"shell_accepted": True,
                "activation": {"success": True, "activated_title": "Google"}}

    def start_file(self, path):
        self.files.append(path)
        return {"path": path, "opened": True}


def test_search_browser_opens_google_in_system_browser(tmp_path):
    ex = _ex(tmp_path)
    ex.launcher = _FakeLauncher()
    out = ex_mod._search_browser(ex, {"query": "dhaka weather"})
    assert out["url"].startswith("https://www.google.com/search?q=dhaka+weather")
    assert out["managed"] is False and out["backend"] == "system"


class _FakeInputs:
    def __init__(self):
        self.sent: list[tuple] = []

    def type_keys(self, window, keys):
        self.sent.append((window, keys))


def test_browser_key_sends_to_chrome_window(tmp_path, monkeypatch):
    wins = [{"title": "GitHub - Google Chrome", "class": "Chrome_WidgetWin",
             "pid": 7, "visible": True}]
    monkeypatch.setattr("myagent.tools.window_manager.WindowManager.enumerate_windows",
                        lambda self: wins)
    ex = _ex(tmp_path)
    ex.inputs = _FakeInputs()
    out = ex_mod._browser_key(ex, {"action": "reload"})
    assert out["keys_sent"] == "{F5}" and out["window"].startswith("GitHub")
    assert ex.inputs.sent == [("GitHub - Google Chrome", "{F5}")]

    monkeypatch.setattr("myagent.tools.window_manager.WindowManager.enumerate_windows",
                        lambda self: [])
    with pytest.raises(ToolFailed):     # no Chrome open → say so, never fake it
        ex_mod._browser_key(ex, {"action": "back"})


def test_play_media_file_and_folder(tmp_path):
    ex = _ex(tmp_path)
    ex.launcher = _FakeLauncher()
    music = tmp_path / "music"
    music.mkdir()
    (music / "b.txt").write_text("x", encoding="utf-8")
    (music / "song.mp3").write_bytes(b"mp3")
    out = ex_mod._play_media(ex, {"path": str(music)})
    assert out["path"].endswith("song.mp3") and out["from_folder"] is True
    assert ex.launcher.files == [out["path"]]

    with pytest.raises(ToolFailed):     # not a media file
        ex_mod._play_media(ex, {"path": str(music / "b.txt")})


def test_play_media_without_launcher_fails_loudly(tmp_path):
    ex = _ex(tmp_path)
    song = tmp_path / "s.mp3"
    song.write_bytes(b"x")
    with pytest.raises(ToolFailed):
        ex_mod._play_media(ex, {"path": str(song)})


# ── windows / clipboard / lock (Windows backends; honest on Linux) ───────────

def test_list_windows_maps_enumeration(tmp_path, monkeypatch):
    fake = [{"title": "Chrome", "class": "Chrome_WidgetWin", "pid": 1, "visible": True},
            {"title": "", "class": "X", "pid": 2, "visible": False}]
    monkeypatch.setattr("myagent.tools.window_manager.WindowManager.enumerate_windows",
                        lambda self: fake)
    ex = _ex(tmp_path)
    out = ex_mod._list_windows(ex, {})
    assert out["count"] == 2 and out["windows"][0]["title"] == "Chrome"


@pytest.mark.skipif(WIN32, reason="clipboardpywin32 exists on Windows; Linux must fail honestly")
def test_clipboard_without_backend_fails_loudly(tmp_path):
    ex = _ex(tmp_path)
    with pytest.raises(ToolFailed):
        ex_mod._get_clipboard(ex, {})


@pytest.mark.skipif(WIN32, reason="Windows-only backends; Linux must fail honestly")
def test_recycle_and_shutdown_fail_loudly_off_windows(tmp_path):
    ex = _ex(tmp_path)
    with pytest.raises(ToolFailed):
        ex_mod._empty_recycle_bin(ex, {})
    with pytest.raises(ToolFailed):     # never run Linux's own shutdown dialect
        ex_mod._shutdown_pc(ex, {"in_minutes": 5})
    with pytest.raises(ToolFailed):
        ex_mod._cancel_shutdown(ex, {})


def test_recycle_shutdown_now_ride_voice_by_user_directive(tmp_path):
    # v13.15.1 kept these chat-only; v13.16 the user overruled that himself
    # ("আমিই তো বলব — আমার ভয়েসই যাবে"): his spoken instruction is the consent.
    raw = json.load(open(ROOT / "apps/desktop/src/lib/voice-tools.json", encoding="utf-8"))
    names = raw if isinstance(raw, list) else raw["tools"]
    names = [t["name"] if isinstance(t, dict) else t for t in names]
    for v in ("empty_recycle_bin", "shutdown_pc", "cancel_shutdown"):
        assert v in names, v


@pytest.mark.skipif(WIN32, reason="LockWorkStation is Windows-only")
def test_lock_pc_without_windows_fails_loudly(tmp_path):
    ex = _ex(tmp_path)
    with pytest.raises(ToolFailed):
        ex_mod._lock_pc(ex, {})


# ── local chat intents ───────────────────────────────────────────────────────

def _steps(goal: str):
    p = local_plan(goal)
    return [(s.verb, s.args) for s in p.steps] if p else []


def test_local_intents_lock_calculate_reminder():
    assert _steps("পিসি লক করো") == [("lock_pc", {})]
    assert _steps("lock koro") == [("lock_pc", {})]
    assert _steps("unlock account") == []            # never lock on "unlock"
    assert _steps("45*12 কত হয়") == [("calculate", {"expression": "45*12"})]
    assert _steps("calculate (3+4)/2")[0][0] == "calculate"
    assert _steps("১০০/৪ কত")[0][1]["expression"] == "100/4"
    got = _steps("৫ মিনিট পর ওষুধ খেতে মনে করিয়ে দিও")
    assert got == [("set_reminder", {"text": "ওষুধ খেতে", "in_minutes": 5})]
    got = _steps("remind me in 10 minutes to call mom")
    assert got == [("set_reminder", {"text": "call mom", "in_minutes": 10})]
    got = _steps("সকাল 9:30 এ মনে করিয়ে দিও মিটিং")
    assert got == [("set_reminder", {"text": "সকাল এ মিটিং", "at": "09:30"})]


def test_local_intents_windows_clipboard_find():
    assert _steps("কোন কোন window খোলা আছে") == [("list_windows", {})]
    assert _steps("clipboard এ কী আছে") == [("get_clipboard", {})]
    got = _steps("report.pdf খুঁজে দাও")
    assert got == [("search_files", {"query": "report pdf"})]
    # neighbors must stay untouched
    assert _steps("আমার নাম মনে রাখো রহিম")[0][0] == "remember_memory"
    assert _steps("গান চালাও")[0][0] == "open_url"
