"""v13.8 — code-by-code autopsy round (2026-12-24): five real bugs found and fixed.

The user asked for another full code autopsy ("code by code autopsy chalao,
bug pele fix koro, report dio, rating dao"). This round audited the areas the
earlier rounds had not: the approval-card chain (verified complete), the error
mapping layer, the YouTube/song path, the voice start path, the diagnostics
timing, and the theme store (verified clean). Five real defects, each pinned:

1. **mapErr rewrote honest errors into wrong instructions.** Generic substring
   matchers ("token", "api key", "provider", "runtime", "consent") replaced the
   runtime's real messages with guesses — an "OpenRouter API key is not set
   (Settings → Providers → OpenRouter)" error became "No GEMINI API key is
   set — add it in Settings → Voice". Only exact codes/phrases are recognised
   now; everything else passes through unchanged.
2. **A played song's chat reply was "play_youtube → done"** — no title, no
   confirmation, no numbered list — violating the standing requirement "named
   song must play then confirm" and starving the ordinal follow-up.
   formatReply now renders "▶ Playing: <title>", the browser confirmation, the
   numbered list and the honest playback note / search-error note.
3. **The spoken ordinal follow-up ("ফার্স্ট/সেকেন্ড/থার্ড গানটি চালাও") was
   handled NOWHERE deterministically** — it depended on the model understanding
   an ordinal AND on the numbered list surviving in history (it never did, see
   bug 2). The runtime now remembers the SHOWN list and answers an ordinal
   command by opening that exact remembered entry — offline, deterministic, and
   with a polite question when there is no list yet / the number is out of range.
4. **The doctor could outlive its own deadline.** The vision live probe had no
   bound and six 8 s network probes could push the device self-test past its
   120 s ToolInvoke limit — the vision probe is now hard-bounded to 30 s (a
   daemon thread) and each network probe takes 5 s.
5. **A voice-start failure swallowed the real reason** — now named, bounded.
"""
import asyncio
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest  # noqa: E402

import myagent.net as net  # noqa: E402
from myagent.orchestration.local_intents import ordinal_song_index  # noqa: E402
from myagent.providers import router as router_mod  # noqa: E402
from myagent.tools.executor import Evidence  # noqa: E402


# ── 3a. the ordinal detector ─────────────────────────────────────────────────

def test_ordinal_song_index_positive_and_strict():
    assert ordinal_song_index("থার্ড গানটি চালাও") == 3
    assert ordinal_song_index("ফার্স্ট গানটা চালাও") == 1
    assert ordinal_song_index("second song play করো") == 2
    assert ordinal_song_index("তৃতীয় গানটা দাও") == 3
    assert ordinal_song_index("২য় গানটা বাজাও") == 2
    # strict: no media word, no play word, no ordinal, negation — all None
    assert ordinal_song_index("গানটা চালাও") is None
    assert ordinal_song_index("থার্ড ক্লাসে যাই") is None
    assert ordinal_song_index("থার্ড") is None
    assert ordinal_song_index("থার্ড গানটা চালাও না") is None


# ── 3b. the runtime answers an ordinal from the SHOWN list ──────────────────

def _runtime(tmp_path):
    from myagent.policy.policy import PolicyEngine
    from myagent.providers.router import FixtureProvider, Router
    from myagent.runtime import Runtime
    from myagent.storage.db import Store, Vault
    from myagent.tools.executor import Executor
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    fix = tmp_path / "plan.json"
    fix.write_text(json.dumps({"text": "{}", "model": "recorded"}), encoding="utf-8")
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    return Runtime(router=Router([FixtureProvider(fix)]), store=store, engine=eng,
                   executor=Executor(engine=eng, trash_dir=tmp_path / "trash"))


def _capture_execute(rt):
    calls = []

    def fake_execute(verb, args, approval=None):
        calls.append((verb, dict(args)))
        return Evidence(verb=verb, ok=True,
                        data={"url": args.get("url", ""), "shell_accepted": True},
                        ms=1, verified=True)

    rt.executor.execute = fake_execute
    return calls


def test_ordinal_command_opens_the_remembered_entry(tmp_path):
    rt = _runtime(tmp_path)
    calls = _capture_execute(rt)
    rt.last_media = {"query": "রূপসাগর",
                     "results": [{"index": 1, "title": "One", "url": "https://y/1"},
                                 {"index": 2, "title": "Two", "url": "https://y/2"},
                                 {"index": 3, "title": "Three", "url": "https://y/3"}]}
    out = asyncio.run(rt.handle_command("থার্ড গানটি চালাও", lang="bn"))
    assert out["state"] == "completed"
    assert calls == [("open_url", {"url": "https://y/3"})]     # the SHOWN list's #3
    assert out["plan"]["steps"][0]["why"].startswith("play song #3")


def test_ordinal_out_of_range_asks_politely(tmp_path):
    rt = _runtime(tmp_path)
    calls = _capture_execute(rt)
    rt.last_media = {"query": "q",
                     "results": [{"index": 1, "title": "Only", "url": "https://y/1"}]}
    out = asyncio.run(rt.handle_command("থার্ড গানটি চালাও", lang="bn"))
    assert out["plan"]["question"] and "only has 1" in out["plan"]["question"]
    assert calls == []                                          # nothing was opened


def test_ordinal_without_a_list_says_so(tmp_path):
    rt = _runtime(tmp_path)
    calls = _capture_execute(rt)
    out = asyncio.run(rt.handle_command("সেকেন্ড গানটা চালাও", lang="bn"))
    assert "no song list yet" in out["plan"]["question"].lower()
    assert calls == []


def test_shown_list_is_remembered_after_play_youtube(tmp_path):
    rt = _runtime(tmp_path)
    ev = Evidence(verb="play_youtube", ok=True,
                  data={"query": "ক", "url": "https://y/1",
                        "results": [{"index": 1, "title": "One", "url": "https://y/1"}]},
                  ms=1, verified=True)
    rt.executor.execute = lambda verb, args, approval=None: ev
    from myagent.runtime import Task
    rt._run_with_recovery(Task("t13800000000"), "play_youtube", {"query": "ক"},
                          risk_class="write")
    assert rt.last_media["query"] == "ক"
    assert rt.last_media["results"][0]["title"] == "One"


# ── 4. the doctor cannot outlive its own deadline ───────────────────────────

def test_doctor_vision_probe_is_hard_bounded(monkeypatch, tmp_path):
    import myagent.tools.doctor as doctor_mod
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    monkeypatch.setattr(net, "probe", lambda url, timeout=8.0: (True, "reachable"))
    monkeypatch.setattr(doctor_mod, "VISION_PROBE_S", 0.2)

    class SlowRouter:
        def describe_image(self, png, prompt):
            time.sleep(1.0)                 # a dead network taking its time
            return "ok"

    class Ex:
        screen = None
        system = None
        radio = None
        config = {}

    t0 = time.monotonic()
    report = doctor_mod.doctor_report(Ex(), SlowRouter())
    took = time.monotonic() - t0
    by_name = {c["name"]: c for c in report["checks"]}
    assert by_name["vision"]["ok"] is False
    assert "did not answer within" in by_name["vision"]["detail"]
    assert took < 0.9                      # the diagnosis returned in time
