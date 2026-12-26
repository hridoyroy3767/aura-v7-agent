"""v7.1 — the four Phase 0 gaps as executable proof.

1. `open_app` really launches (injected launcher, verifier sees pid + window).
2. audio/status/radio verbs: real backend or a loud refusal, never a fake number.
3. research: parsers extract only what the page says; the summariser seam may
   restate rows and never invent them; `ToolInvoke` is the voice bridge.
4. contacts: find, never guess.

Nothing here talks to the network or the OS: every backend is a fixture, exactly
like the rest of the suite. The Windows-only paths are covered by their refusal
behaviour off Windows and by CI on windows-latest.
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest

from myagent.errors import AuraError, Code, ToolFailed
from myagent.orchestration.verifier import Verifier
from myagent.policy.policy import PolicyEngine
from myagent.providers.router import FixtureProvider, Router
from myagent.research.providers import FixtureProvider as ResearchFixture
from myagent.research.search import WebResearcher
from myagent.runtime import Runtime
from myagent.storage.db import Store, Vault
from myagent.tools.apps import AppLauncher, installed_path, resolve_app
from myagent.tools.contacts import ContactBook
from myagent.tools.executor import Executor
from myagent.tools.radio import RadioControl, WindowsRadioBackend
from myagent.tools.status import StatusProbe, settings_uri
from myagent.tools.system import PycawBackend, SystemControl

# ── 1. open_app: a real launch behind an injected backend ────────────────────

class FakeLauncher:
    def __init__(self, *, pid=4242, title="Untitled"):
        self.pid, self.title, self.calls = pid, title, []

    def launch(self, exe_id, spec):
        path = spec["path"]
        self.calls.append((exe_id, path))
        # P0.1: the real launcher's evidence ALWAYS carries the activation
        # verdict — a fake without one is (honestly) unverified foreground.
        return {"exe_id": exe_id, "pid": self.pid, "path": path,
                "window_title": self.title, "launched": True,
                "activation": {"success": True, "foreground": True,
                               "activated_title": self.title, "error": None}}

    def start_uri(self, uri):
        return {"uri": uri, "shell_accepted": True,
                "activation": {"success": True, "foreground": True,
                               "activated_title": "Fake Window", "error": None}}


def test_open_app_launches_through_the_backend_and_the_verifier_says_ok(tmp_path):
    from myagent.tools.executor import Executor
    eng = PolicyEngine(allow_roots=(tmp_path.resolve(),))
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash",
                  launcher=AppLauncher(backend=FakeLauncher()))
    ev = ex.execute("open_app", {"exe_id": "notepad"})
    assert ev.data["pid"] == 4242
    assert ev.data["launched"] is True
    assert ev.data["window_title"] == "Untitled"
    assert ev.data["path"].lower().endswith("notepad.exe")
    verdict = Verifier().verify(ev.to_dict())
    assert verdict.status == "ok", verdict


def test_open_app_without_a_window_stays_uncertain_and_without_a_pid_too():
    base = {"ok": True, "verb": "open_app", "verified": True, "ms": 3}
    v = Verifier().verify({**base, "data": {"exe_id": "notepad", "path": "C:\\Windows\\System32\\notepad.exe",
                                            "pid": 4242, "window_title": "", "launched": True}})
    assert v.status == "uncertain" and "window" in v.reason
    v2 = Verifier().verify({**base, "data": {"exe_id": "notepad", "path": "x",
                                             "pid": None, "window_title": None}})
    assert v2.status == "uncertain"


def test_open_app_fails_loudly_without_a_launcher_backend(tmp_path):
    eng = PolicyEngine(allow_roots=(tmp_path.resolve(),))
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash")
    with pytest.raises(AuraError) as e:
        ex.execute("open_app", {"exe_id": "notepad"})
    assert e.value.code is Code.E_TOOL_FAILED
    assert "launcher backend" in str(e.value)


def test_installed_path_walks_candidates_and_lists_where_it_looked(tmp_path):
    present = tmp_path / "app.exe"
    present.write_bytes(b"mz")
    spec = {"path": str(tmp_path / "missing.exe"), "candidates": [str(tmp_path / "missing.exe"), str(present)]}
    assert installed_path(spec) == str(present)
    with pytest.raises(ToolFailed) as e:
        installed_path({"path": r"C:\nope\a.exe"})
    assert "checked" in str(e.value) and "C:" in str(e.value)


def test_unknown_exe_id_is_scope_denied_and_settings_uri_is_a_fixed_map(tmp_path):
    with pytest.raises(AuraError) as e:
        resolve_app("definitely-not-listed")
    assert e.value.code is Code.E_SCOPE_DENIED
    assert settings_uri("sound") == "ms-settings:sound"
    assert settings_uri("windows_update") == "ms-settings:windowsupdate"
    with pytest.raises(ToolFailed):
        settings_uri("hacked:format")


def test_windows_launcher_only_opens_safe_uri_shapes():
    from myagent.tools.apps import WindowsLauncher
    for bad in ("file:///C:/Windows/System32/cmd.exe", "javascript:alert(1)",
                "\\\\attacker\\share\\payload.exe", "ftp://x.example/f"):
        with pytest.raises(ToolFailed) as e:
            WindowsLauncher().start_uri(bad)
        assert "refusing unsafe uri" in str(e.value)


def test_open_url_validates_the_scheme_before_any_backend(tmp_path):
    from myagent.tools.apps import validate_web_url
    assert validate_web_url(" https://www.youtube.com ") == "https://www.youtube.com"
    for bad in ("javascript:alert(1)", "file:///etc/passwd", "ftp://x", "notaurl",
                "https://"):
        with pytest.raises(AuraError) as e:
            validate_web_url(bad)
        assert e.value.code is Code.E_SCHEMA_INVALID
    # end-to-end through the executor with a fake launcher
    eng = PolicyEngine(allow_roots=(tmp_path.resolve(),))
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash",
                  launcher=AppLauncher(backend=FakeLauncher()))
    ev = ex.execute("open_url", {"url": "https://www.youtube.com"})
    assert ev.data["url"] == "https://www.youtube.com"
    assert ev.data["uri"] == "https://www.youtube.com"
    assert ev.data["shell_accepted"] is True
    verdict = Verifier().verify(ev.to_dict())
    assert verdict.status == "ok", verdict
    with pytest.raises(AuraError) as e:
        ex.execute("open_url", {"url": "javascript:alert(1)"})
    assert e.value.code is Code.E_SCHEMA_INVALID


def test_settings_opens_home_when_no_section_is_named(tmp_path):
    assert settings_uri(None) == "ms-settings:"
    assert settings_uri("") == "ms-settings:"
    eng = PolicyEngine(allow_roots=(tmp_path.resolve(),))
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash",
                  launcher=AppLauncher(backend=FakeLauncher()))
    ev = ex.execute("open_windows_settings", {})
    assert ev.data["uri"] == "ms-settings:"
    assert ev.data["shell_accepted"] is True and ev.data["section"] is None
    verdict = Verifier().verify(ev.to_dict())
    assert verdict.status == "ok", verdict
    # a named section still maps to its own URI
    ev2 = ex.execute("open_windows_settings", {"section": "sound"})
    assert ev2.data["uri"] == "ms-settings:sound"


# ── 2. audio / status / radios: backend or loud refusal ─────────────────────

class FakeAudio:
    def __init__(self):
        self.level, self.muted = 55, False

    def set_level(self, level):
        self.level = level
        return self.level

    def get_level(self):
        return self.level

    def set_mute(self, muted):
        self.muted = muted
        return self.muted

    def get_mute(self):
        return self.muted


def test_volume_read_and_mute_come_from_the_backend_not_from_thin_air():
    audio = FakeAudio()
    ctl = SystemControl(backend=audio)
    assert ctl.get_volume() == {"level": 55, "muted": False}
    # `changed` follows the set_volume convention: False means the request was reflected
    assert ctl.set_mute(True) == {"muted": True, "requested": True, "changed": False}
    assert ctl.set_volume(30)["level"] == 30
    # round trip: what we read back is what the "OS" reports
    assert ctl.get_volume()["level"] == 30


def test_audio_and_status_verbs_refuse_without_a_backend():
    with pytest.raises(ToolFailed) as e:
        SystemControl().get_volume()
    assert "backend" in str(e.value)
    with pytest.raises(ToolFailed) as e:
        SystemControl().set_mute(True)
    assert "backend" in str(e.value)
    with pytest.raises(ToolFailed) as e:
        StatusProbe().snapshot()
    assert "status backend" in str(e.value)
    with pytest.raises(ToolFailed) as e:
        RadioControl().set_state("wifi", False)
    assert "radio backend" in str(e.value)


def test_status_probe_requires_every_declared_field():
    class Partial:
        def snapshot(self):
            return {"battery_percent": 80}
    with pytest.raises(ToolFailed) as e:
        StatusProbe(backend=Partial()).snapshot()
    assert "checked_at" in str(e.value)


def test_status_probe_passes_through_a_complete_snapshot():
    full = {"battery_percent": 80, "on_ac": True, "disk_free_bytes": 10,
            "disk_total_bytes": 20, "ram_percent": 40, "cpu_percent": 5,
            "network_connected": True, "checked_at": 1.0}
    out = StatusProbe(backend=type("B", (), {"snapshot": lambda self: full})()).snapshot()
    assert out["battery_percent"] == 80 and out["checked_at"] == 1.0


def test_radio_backend_names_an_unknown_radio_before_touching_windows():
    with pytest.raises(ToolFailed) as e:
        WindowsRadioBackend().set_state("cellular", True)
    assert "unknown radio" in str(e.value)


def test_pycaw_backend_says_the_library_is_missing_off_windows():
    if sys.platform == "win32":
        pytest.skip("on Windows pycaw is installed; the real read-back needs an "
                    "audio device and is claimed only after a hardware run")
    with pytest.raises(ToolFailed) as e:
        PycawBackend().get_level()
    # off Windows pycaw/comtypes are absent (win32-marked in the lock)
    assert "pycaw" in str(e.value) or "comtypes" in str(e.value)


# ── 3. contacts: find, never guess ──────────────────────────────────────────

def _book(tmp_path, rows):
    p = tmp_path / "contacts.json"
    p.write_text(json.dumps({"contacts": rows}), encoding="utf-8")
    return ContactBook(path=p)


def test_contact_search_returns_exactly_one_and_asks_on_ambiguity(tmp_path):
    book = _book(tmp_path, [
        {"name": "Rahim", "phone": "+8801711111111", "channel": "whatsapp"},
        {"name": "Rahim Karim", "phone": "+8801722222222", "channel": "telegram"},
        {"name": "Fatema", "phone": "+8801733333333", "channel": "whatsapp"},
    ])
    out = book.search("Fatema")
    assert out["exact"] is True and out["matches"][0]["name"] == "Fatema"
    ambiguous = book.search("Rahim")
    assert ambiguous["exact"] is False
    assert {m["name"] for m in ambiguous["matches"]} == {"Rahim", "Rahim Karim"}
    # platform narrows the field before the ambiguity rule applies
    only_telegram = book.search("Rahim", platform="telegram")
    assert only_telegram["exact"] is True


def test_contact_search_never_invents_and_a_missing_file_is_zero_contacts(tmp_path):
    with pytest.raises(ToolFailed) as e:
        ContactBook(path=tmp_path / "absent.json").search("Nobody")
    assert "no contact matches" in str(e.value)
    assert "absent.json" in str(e.value)
    # digits work as a query too
    book = _book(tmp_path, [{"name": "Rahim", "phone": "+8801711111111"}])
    assert book.search("01711")["exact"] is True


# ── 4. research: extract, bound, restate — never invent ─────────────────────

DDG_PAGE = b"""<html><body>
<a rel="nofollow" class="result__a" href="https://example.com/a">Example A</a>
<a class="result__snippet" href="https://example.com/a">Snippet <b>one</b></a>
<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fnews.example.com%2Fx">Wrapped</a>
<a class="result__snippet">Second snippet</a>
<a rel="nofollow" class="result__a" href="javascript:void(0)">Bad</a>
</body></html>"""

NEWS_RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Feed</title>
<item><title>Headline One</title><link>https://news.example.com/1</link>
<pubDate>Mon, 15 Dec 2025 10:00:00 GMT</pubDate><description>About &lt;b&gt;one&lt;/b&gt;</description></item>
<item><title>No date</title><link>https://news.example.com/2</link></item>
</channel></rss>"""


def test_duckduckgo_parser_keeps_only_real_links_and_unwraps_redirects():
    from myagent.research.providers import parse_duckduckgo_html
    rows = parse_duckduckgo_html(DDG_PAGE)
    assert [r.url for r in rows] == ["https://example.com/a", "https://news.example.com/x"]
    assert rows[0].title == "Example A" and rows[0].snippet == "Snippet one"
    assert rows[1].title == "Wrapped"


def test_news_rss_parser_carries_real_dates_and_drops_junk():
    from myagent.research.providers import SearchError, parse_bing_news_rss
    rows = parse_bing_news_rss(NEWS_RSS)
    assert len(rows) == 2
    assert rows[0].published == "2025-12-15"
    assert rows[1].published is None
    with pytest.raises(SearchError):
        parse_bing_news_rss(b"not xml at all <<<")


def test_researcher_shapes_and_bounds_every_row(tmp_path, monkeypatch):
    monkeypatch.delenv("AURA_RESEARCH_FIXTURE", raising=False)
    page = tmp_path / "page.html"
    page.write_bytes(DDG_PAGE)
    researcher = WebResearcher(provider=ResearchFixture(str(page)))
    out = researcher.search_web("anything")
    assert out["live"] is False and out["provider"] == "fixture"
    assert out["query"] == "anything"
    assert all(r["url"].startswith("http") for r in out["results"])
    with pytest.raises(ToolFailed):
        researcher.search_web("   ")
    with pytest.raises(ToolFailed):
        researcher.search_web("x" * 401)


def test_news_verb_parses_the_fixture_feed(tmp_path):
    feed = tmp_path / "feed.xml"
    feed.write_bytes(NEWS_RSS)
    out = WebResearcher(provider=ResearchFixture(str(feed))).get_latest_news("dhaka", max_results=5)
    assert out["results"][0]["published"] == "2025-12-15"
    assert out["results"][0]["url"] == "https://news.example.com/1"


def test_summarise_compose_locks_the_answer_to_the_rows():
    from myagent.research.summarize import compose, parse_answer
    rows = [{"title": "T", "url": "https://e.com/1", "snippet": "S", "published": "2025-12-15"}]
    system, user = compose("dhaka", rows, news=True)
    assert "https://e.com/1" in user and "[1]" in user
    assert "Answer ONLY from the results below" in system and "do not contain" in system
    assert parse_answer(None) is None
    assert parse_answer("   ") is None
    assert parse_answer(" উত্তর ") == "উত্তর"


# ── 5. ToolInvoke: the voice bridge through the same policy gate ────────────

def _runtime(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    fix = tmp_path / "plan.json"
    fix.write_text(json.dumps({"text": json.dumps({"steps": []}), "model": "recorded"}),
                   encoding="utf-8")
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash")
    rt = Runtime(router=Router([FixtureProvider(fix)]), store=store, engine=eng, executor=ex)
    return rt, ex


def test_toolinvoke_executes_an_r0_verb_and_reports_the_evidence(tmp_path):
    rt, ex = _runtime(tmp_path)
    ex.system = SystemControl(backend=FakeAudio())
    out = asyncio.run(rt.handle_tool_invoke({"verb": "get_volume", "args": {}}))
    assert out["ok"] is True
    assert out["result"]["data"]["level"] == 55
    assert out["verification"]["status"] == "ok"


def test_toolinvoke_r3_parks_then_executes_on_approval(tmp_path):
    # v13.25.3 (user directive "smart" scope): a spoken R3 now PARKS for the
    # Allow/Deny banner instead of executing on the word. The v13.16 field
    # bug (refusal → improvised permission apology) stays fixed because the
    # park returns a real pending_approval the frontend resolves. Approval
    # executes; R5 and unknown verbs still refuse outright.
    rt, _ = _runtime(tmp_path)
    target = tmp_path / "Documents" / "x.txt"
    target.write_text("bye", encoding="utf-8")
    out = asyncio.run(rt.handle_tool_invoke(
        {"verb": "trash", "args": {"path": str(target)}}))
    assert out["ok"] is False and out["pending_approval"] is True
    assert out["approvals"][0]["verb"] == "trash"
    assert target.exists()              # NOT executed before the human says yes
    res = rt.handle_confirm(out["approvals"][0]["approval_id"], "approve")
    assert res["state"] == "completed"
    assert not target.exists()          # executed only after approval
    with pytest.raises(AuraError) as e:
        asyncio.run(rt.handle_tool_invoke({"verb": "run_shell", "args": {}}))
    assert e.value.code in (Code.E_POLICY_DENY, Code.E_UNTRUSTED_INSTRUCTION,
                            Code.E_SCHEMA_INVALID)
    with pytest.raises(AuraError) as e:
        asyncio.run(rt.handle_tool_invoke({"verb": "drop_tables", "args": {}}))
    assert e.value.code is Code.E_SCHEMA_INVALID


def test_toolinvoke_validates_args_and_returns_tool_failures_as_data(tmp_path):
    rt, ex = _runtime(tmp_path)
    with pytest.raises(AuraError) as e:
        asyncio.run(rt.handle_tool_invoke({"verb": "set_volume", "args": {"level": 999}}))
    assert e.value.code is Code.E_SCHEMA_INVALID
    with pytest.raises(AuraError) as e:
        asyncio.run(rt.handle_tool_invoke({"verb": "get_volume", "args": {"extra": 1}}))
    assert e.value.code is Code.E_SCHEMA_INVALID
    # a real tool failure comes back as {ok:false, error} for the voice to speak
    out = asyncio.run(rt.handle_tool_invoke({"verb": "get_volume", "args": {}}))
    assert out["ok"] is False
    assert out["error"]["code"] == "E_TOOL_FAILED"
    assert "backend" in out["error"]["message"]


def test_toolinvoke_rejects_a_malformed_envelope_payload(tmp_path):
    rt, _ = _runtime(tmp_path)
    with pytest.raises(AuraError) as e:
        asyncio.run(rt.handle_tool_invoke({"verb": 7, "args": {}}))
    assert e.value.code is Code.E_SCHEMA_INVALID
    with pytest.raises(AuraError) as e:
        asyncio.run(rt.handle_tool_invoke({"verb": "get_volume"}))
    assert e.value.code is Code.E_SCHEMA_INVALID


# ── 6. the summariser seam in handle_command ────────────────────────────────

def test_handle_command_runs_a_search_plan_and_keeps_the_rows(tmp_path, monkeypatch):
    monkeypatch.delenv("AURA_RESEARCH_FIXTURE", raising=False)
    rt, ex = _runtime(tmp_path)
    page = tmp_path / "page.html"
    page.write_bytes(DDG_PAGE)
    ex.research = WebResearcher(provider=ResearchFixture(str(page)))
    # plan fixture that runs search_web through the recorded planner
    fix = tmp_path / "plan.json"
    fix.write_text(json.dumps({
        "text": json.dumps({"steps": [{"verb": "search_web", "args": {"query": "dhaka weather"}}]}),
        "model": "recorded"}), encoding="utf-8")
    out = asyncio.run(rt.handle_command("dhaka weather"))
    assert out["state"] == "completed"
    row = out["results"][0]["data"]
    assert row["results"][0]["url"] == "https://example.com/a"
    # the router's fixture text is not a real answer to this query — the seam may
    # restate rows, and with no model at all `research` is simply absent/None
    research = out.get("research")
    if research is not None:
        assert research["rows"] >= 1
