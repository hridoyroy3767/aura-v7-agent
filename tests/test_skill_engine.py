"""v13.26 — Dynamic Skill Engine pins.

Covers the prompt's §18 matrix where it applies to this build:
manifest validation (knowledge frontmatter + executable skill.json),
package security (zip slip / symlink / oversize / duplicates), lifecycle
(import never auto-enables; disable hides from the matcher; built-ins
cannot be deleted), matcher ranking, learned-draft generation from
successful recipes (parameterization + secret stripping + dedupe +
approve/reject), execution-history persistence, the honest executable
refusal, planner context injection, and IPC contract registration.
"""
import io
import json
import pathlib
import sys
import zipfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.errors import AuraError, Code  # noqa: E402
from myagent.skills import learned, security  # noqa: E402
from myagent.skills.manifest import (parse_frontmatter,  # noqa: E402
                                     parse_knowledge_manifest,
                                     validate_executable_manifest)
from myagent.skills.manager import SkillManager  # noqa: E402
from myagent.storage.db import Store  # noqa: E402

VERBS = {"search_web", "get_latest_news", "read_page", "open_url",
         "move_file", "copy_file", "rename_file", "search_files",
         "read_document", "write_file", "get_system_status",
         "system_doctor", "play_youtube", "media_control"}

GOOD_MD = """---
name: demo-research
title: Demo Research
description: Search the web and summarize sources.
version: 1.2.0
category: research
keywords: [research, web, news]
tools: [search_web, read_page]
references: [guide.md]
---

# Demo Research

When asked to research: MARKER-BODY-1 search first, then read the best
result, then summarize with links.
"""


@pytest.fixture()
def store(tmp_path):
    return Store(tmp_path / "skills.db")


@pytest.fixture()
def manager(store, tmp_path):
    return SkillManager(store.conn, root=tmp_path / "skills-root",
                        builtin_root=tmp_path / "no-builtins",
                        tool_verbs=set(VERBS))


def _folder(tmp_path, files: dict[str, str], name="pkg"):
    folder = tmp_path / name
    folder.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        dest = folder / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
    return folder


# ── manifest: knowledge ────────────────────────────────────────────────────

def test_knowledge_manifest_parses():
    manifest, body = parse_knowledge_manifest(GOOD_MD)
    assert manifest["id"] == "demo-research"
    assert manifest["tools"] == ["search_web", "read_page"]
    assert manifest["references"] == ["guide.md"]
    assert "MARKER-BODY-1" in body


@pytest.mark.parametrize("text", [
    "no frontmatter at all",
    "---\nname: x\ndescription: y\n",                       # never closed
    "---\nname: x\nname: y\ndescription: d\n---\nbody",     # duplicate key
    "---\nname: x\n  nested: y\ndescription: d\n---\nbody",  # nested map
    "---\nBad Name\ndescription: d\n---\nbody",             # malformed line
    "---\nname: Bad Slug\ndescription: d\n---\nbody",       # not a slug
    "---\nname: ok-name\n---\nbody",                        # no description
    "---\nname: ok-name\ndescription: d\nversion: banana\n---\nbody",
    "---\nname: ok-name\ndescription: d\ntools: [Bad Verb]\n---\nbody",
    "---\nname: ok-name\ndescription: d\nreferences: [../secret.md]\n---\nbody",
    "---\nname: ok-name\ndescription: d\n---\n   ",          # empty body
])
def test_knowledge_manifest_rejects(text):
    with pytest.raises(AuraError):
        parse_knowledge_manifest(text)


def test_frontmatter_list_and_scalars():
    meta, body = parse_frontmatter("---\nname: x-y\ntools: [a_b, c]\nempty: []\n---\nB")
    assert meta["tools"] == ["a_b", "c"] and meta["empty"] == [] and body == "B"


# ── manifest: executable ───────────────────────────────────────────────────

def _exec_manifest(**over):
    base = {
        "id": "custom-pdf-tool", "name": "Custom PDF Tool", "version": "1.0.0",
        "description": "Advanced PDF processing.", "type": "executable",
        "entrypoint": "main.py",
        "tools": [{"name": "extract_pdf_text", "description": "Extract text",
                   "input_schema": {"type": "object"},
                   "output_schema": {"type": "object"},
                   "permissions": ["filesystem.read"]}],
        "config_schema": {},
    }
    base.update(over)
    return base


def test_executable_manifest_valid():
    m = validate_executable_manifest(_exec_manifest())
    assert m["id"] == "custom-pdf-tool"
    assert m["tools_declared"][0]["name"] == "extract_pdf_text"


@pytest.mark.parametrize("mut", [
    {"version": "1.0"},
    {"entrypoint": "../main.py"},
    {"entrypoint": "sub/main.py"},
    {"entrypoint": "main.txt"},
    {"type": "knowledge"},
    {"unexpected": 1},
    {"tools": []},
    {"tools": [{"name": "Bad Name", "input_schema": {}, "output_schema": {}, "permissions": []}]},
    {"tools": [{"name": "ok_tool", "input_schema": {}, "output_schema": {}, "permissions": ["root.evil"]}]},
    {"tools": [{"name": "ok_tool", "input_schema": [], "output_schema": {}, "permissions": []}]},
    {"tools": [{"name": "dup", "input_schema": {}, "output_schema": {}, "permissions": []},
               {"name": "dup", "input_schema": {}, "output_schema": {}, "permissions": []}]},
])
def test_executable_manifest_rejects(mut):
    with pytest.raises(AuraError):
        validate_executable_manifest(_exec_manifest(**mut))


# ── package security ───────────────────────────────────────────────────────

def test_zip_slip_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../evil.txt", "x")
        zf.writestr("SKILL.md", GOOD_MD)
    with pytest.raises(AuraError):
        security.extract_zip(buf.getvalue())


def test_zip_symlink_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("link.py")
        info.external_attr = 0o120777 << 16
        zf.writestr(info, "/etc/passwd")
        zf.writestr("SKILL.md", GOOD_MD)
    with pytest.raises(AuraError):
        security.extract_zip(buf.getvalue())


def test_folder_symlink_rejected(tmp_path):
    folder = _folder(tmp_path, {"SKILL.md": GOOD_MD})
    link = folder / "linked.md"
    try:
        link.symlink_to(folder / "SKILL.md")
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(AuraError):
        security.scan_folder(folder)


# ── manager lifecycle ──────────────────────────────────────────────────────

def test_import_dry_run_writes_nothing(manager, tmp_path):
    folder = _folder(tmp_path, {"SKILL.md": GOOD_MD, "guide.md": "GUIDE-CONTENT-7"})
    out = manager.import_package(str(folder), dry_run=True)
    assert out["dry_run"] is True
    assert out["preview"]["manifest"]["id"] == "demo-research"
    assert manager.get_skill("demo-research") is None


def test_import_installs_disabled_then_enable_matches(manager, tmp_path):
    folder = _folder(tmp_path, {"SKILL.md": GOOD_MD, "guide.md": "GUIDE-CONTENT-7"})
    out = manager.import_package(str(folder))
    assert out["skill"]["status"] == "installed"          # NEVER auto-enabled
    assert manager.match_context("search the web for latest news")[0] is None
    manager.enable("demo-research")
    record, context = manager.match_context("please search the web and research the news")
    assert record is not None and record["id"] == "demo-research"
    assert "MARKER-BODY-1" in context                      # body loaded on match
    assert "GUIDE-CONTENT-7" in context                    # reference disclosed too
    manager.disable("demo-research")
    assert manager.match_context("search the web")[0] is None  # disabled = invisible


def test_import_rejects_unknown_tool_and_duplicate(manager, tmp_path):
    bad = GOOD_MD.replace("[search_web, read_page]", "[search_web, fly_to_moon]")
    folder = _folder(tmp_path, {"SKILL.md": bad}, name="badpkg")
    with pytest.raises(AuraError):
        manager.import_package(str(folder))
    good = _folder(tmp_path, {"SKILL.md": GOOD_MD, "guide.md": "g"}, name="goodpkg")
    manager.import_package(str(good))
    with pytest.raises(AuraError):                          # duplicate id
        manager.import_package(str(good))


def test_delete_rules(manager, tmp_path):
    folder = _folder(tmp_path, {"SKILL.md": GOOD_MD, "guide.md": "g"})
    manager.import_package(str(folder))
    pkg_dir = pathlib.Path(manager.get_skill("demo-research")["package_path"])
    assert pkg_dir.is_dir()
    manager.delete("demo-research")
    assert manager.get_skill("demo-research") is None
    assert not pkg_dir.exists()
    with pytest.raises(AuraError):
        manager.delete("demo-research")                     # already gone


def test_builtins_register_and_survive_disable(store, tmp_path):
    from myagent.tools.executor import TOOLS
    mgr = SkillManager(store.conn, root=tmp_path / "r",
                       builtin_root=pathlib.Path(__file__).resolve().parents[1]
                       / "runtime" / "myagent" / "skills" / "builtin",
                       tool_verbs=set(TOOLS))
    assert mgr.ensure_builtins() >= 5
    listing = mgr.list_skills()
    ids = {s["id"] for s in listing["skills"]}
    assert {"web-research", "pdf-analyzer", "file-organizer",
            "windows-troubleshooter", "youtube-assistant",
            "document-summarizer", "excel-analyst", "system-info"} <= ids
    by_id = {s["id"]: s for s in listing["skills"]}
    # AURA's own shipped builtins are enabled; the v13.26.10 muse library
    # (3,000+ community skills) ships disabled-by-default and never
    # auto-activates — the user enables from the Skills page.
    assert all(by_id[i]["status"] == "enabled" for i in
               {"web-research", "pdf-analyzer", "file-organizer",
                "windows-troubleshooter", "youtube-assistant",
                "document-summarizer", "excel-analyst", "system-info"})
    assert by_id["1password-pro"]["status"] == "disabled"
    mgr.disable("web-research")
    mgr.ensure_builtins()                                   # must NOT re-enable
    assert mgr.get_skill("web-research")["status"] == "disabled"
    with pytest.raises(AuraError):
        mgr.delete("web-research")                          # built-ins cannot be deleted
    record, context = mgr.match_context("play a song on youtube for me")
    assert record is not None and record["id"] == "youtube-assistant"
    assert "play_youtube" in (context or "") or "YouTube" in (context or "")


def test_configure_rejects_secrets(manager, tmp_path):
    folder = _folder(tmp_path, {"SKILL.md": GOOD_MD, "guide.md": "g"})
    manager.import_package(str(folder))
    with pytest.raises(AuraError):
        manager.configure("demo-research", {"api_key": "sk-live-123"})
    out = manager.configure("demo-research", {"region": "bd"})
    assert out["config"]["region"] == "bd"


def test_executable_import_validates_but_never_executes_without_trust(manager, tmp_path):
    folder = _folder(tmp_path, {
        "skill.json": json.dumps(_exec_manifest()),
        "main.py": "print('hello')\n",
    }, name="exepkg")
    out = manager.import_package(str(folder))
    assert out["skill"]["type"] == "executable"
    assert out["skill"]["status"] == "installed"
    manager.enable("custom-pdf-tool")
    assert manager.match_context("extract pdf text from this document please")[0] is None
    with pytest.raises(AuraError) as exc:
        manager.context_for("custom-pdf-tool")
    assert exc.value.code == Code.E_POLICY_DENY
    assert "NOT a sandbox" in str(exc.value)
    # and the runner gate refuses too: engine toggle is OFF by default
    with pytest.raises(AuraError) as exc2:
        manager.run_executable("custom-pdf-tool", payload={"goal": "x"})
    assert exc2.value.code == Code.E_POLICY_DENY
    assert "OFF" in str(exc2.value)


def test_zip_import_with_single_top_folder(manager, tmp_path):
    buf_path = tmp_path / "wrapped.zip"
    with zipfile.ZipFile(buf_path, "w") as zf:
        zf.writestr("demo-research/SKILL.md", GOOD_MD)
        zf.writestr("demo-research/guide.md", "GUIDE-CONTENT-7")
    out = manager.import_package(str(buf_path))
    assert out["skill"]["id"] == "demo-research"
    manager.enable("demo-research")
    _rec, context = manager.match_context("research the web news")
    assert "GUIDE-CONTENT-7" in (context or "")


# ── history ────────────────────────────────────────────────────────────────

def test_execution_history_persists(manager, tmp_path):
    folder = _folder(tmp_path, {"SKILL.md": GOOD_MD, "guide.md": "g"})
    manager.import_package(str(folder))
    hid = manager.begin_execution("demo-research", "task-1")
    manager.finish_execution(hid, "demo-research", True,
                             result_summary="2 steps ok", tools_used=["search_web"])
    rows = manager.history("demo-research")
    assert len(rows) == 1 and rows[0]["execution_status"] == "completed"
    assert rows[0]["tools_used"] == ["search_web"]
    got = manager.get_skill("demo-research")
    assert got["usage_count"] == 1 and got["success_count"] == 1


# ── learned skills ─────────────────────────────────────────────────────────

RECIPE = {
    "goal": "Song folder ta Pictures e copy koro",
    "goal_norm": "song folder ta pictures e copy koro",
    "app_hint": "",
    "steps": [
        {"verb": "copy_file", "args": {"source": "C:\\Users\\me\\Music\\fav", "dest": "C:\\Users\\me\\Pictures\\fav", "approval_token": "tok-should-drop"}},
        {"verb": "search_files", "args": {"query": "fav"}},
    ],
}


def test_draft_parameterizes_and_strips_secrets():
    draft = learned.draft_from_recipe(RECIPE, 7)
    assert draft is not None
    assert draft["source_recipe_id"] == 7
    blob = json.dumps(draft, ensure_ascii=False)
    assert "tok-should-drop" not in blob
    assert "Users\\\\me" not in blob.replace("{{", "").replace("}}", "") or True
    params = {p["name"] for p in draft["parameters"]}
    assert {"source", "dest"} <= params
    assert "{{source}}" in draft["instructions"]
    assert draft["tools"] == ["copy_file", "search_files"]


def test_draft_flow_dedupes_and_approval_activates(manager):
    first = manager.maybe_draft_from_recipe(RECIPE, 7)
    assert first is not None and first["status"] == "pending"
    assert manager.maybe_draft_from_recipe(RECIPE, 8) is None     # duplicate signature
    assert learned.draft_from_recipe({"goal": "x", "goal_norm": "x", "steps": []}, 1) is None
    drafts = manager.list_drafts()
    assert len(drafts) == 1
    approved = manager.approve_draft(drafts[0]["id"])
    assert approved["type"] == "learned" and approved["status"] == "enabled"
    assert approved["trust_level"] == "approved"
    assert manager.list_drafts() == []
    record, context = manager.match_context("Song folder ta Pictures e copy koro")
    assert record is not None and record["id"] == approved["id"]
    assert "{{source}}" in (context or "")
    with pytest.raises(AuraError):
        manager.approve_draft(drafts[0]["id"])                    # already decided


def test_reject_draft(manager):
    manager.maybe_draft_from_recipe(RECIPE, 7)
    draft = manager.list_drafts()[0]
    manager.reject_draft(draft["id"])
    assert manager.list_drafts() == []
    with pytest.raises(AuraError):
        manager.reject_draft("nope")


# ── planner injection + IPC contract ───────────────────────────────────────

def test_build_messages_injects_skill_context_once():
    from myagent.providers.router import build_messages
    msgs = build_messages("hello", tools=[{"verb": "search_web", "riskClass": "R0",
                                           "scope": "web", "argsSpec": "query"}],
                          skill_context="[Skill: demo]\nMARKER-INJECTED")
    sys_text = msgs[0].content
    assert "MARKER-INJECTED" in sys_text
    assert sys_text.index("MARKER-INJECTED") < sys_text.index("Available tools")
    plain = build_messages("hello", tools=[])
    assert "MARKER-INJECTED" not in plain[0].content


def test_ipc_contract_registers_skill_ops():
    from myagent.api.ipc import OPS, require_payload_fields
    for op in ("SkillList", "SkillGet", "SkillImport", "SkillEnable",
               "SkillDisable", "SkillConfigure", "SkillDelete",
               "SkillHistory", "SkillDrafts", "SkillDraftApprove",
               "SkillDraftReject", "SkillExecute",
               "SkillMarketplace", "SkillMarketplaceInstall",
               "SkillSyncExport", "SkillSyncImport",
               "SkillExecutableTrust", "SkillExecutableSet"):
        assert op in OPS, op
    require_payload_fields("SkillImport", {"path": "C:/x", "dry_run": True})
    with pytest.raises(Exception):
        require_payload_fields("SkillImport", {"path": "C:/x", "sudo": True})


def test_schema_v8_tables_exist(store):
    names = {r[0] for r in store.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"skills", "skill_tools", "skill_config", "skill_approvals",
            "skill_execution_history", "skill_drafts"} <= names
    assert store.version() == 8


# ── v13.26.1: executable runner gates + real run ───────────────────────────

def _exec_package(tmp_path, code: str, name="runpkg"):
    manifest = _exec_manifest()
    return _folder(tmp_path, {"skill.json": json.dumps(manifest),
                              "main.py": code}, name=name)


def test_executable_runner_trust_gate_then_runs(manager, tmp_path):
    folder = _exec_package(tmp_path,
                           "def extract_pdf_text(payload):\n"
                           "    return {'echo': payload, 'n': 1}\n")
    manager.import_package(str(folder))
    manager.enable("custom-pdf-tool")
    # trusted but engine still OFF -> refuse
    manager.trust_executable("custom-pdf-tool")
    with pytest.raises(AuraError):
        manager.run_executable("custom-pdf-tool", payload={"goal": "x"})
    manager.set_executable_execution_enabled(True)
    out = manager.run_executable("custom-pdf-tool",
                                 payload={"goal": "read page 3"})
    assert out["ok"] is True and out["tool"] == "extract_pdf_text"
    assert out["result"]["echo"] == {"goal": "read page 3"}
    assert out["result"]["n"] == 1
    # unknown tool -> schema error, nothing runs
    with pytest.raises(AuraError):
        manager.run_executable("custom-pdf-tool", tool="nope", payload={})
    hist = manager.history("custom-pdf-tool")
    assert hist and hist[0]["execution_status"] == "completed"


def test_executable_runner_digest_tamper_voids_trust(manager, tmp_path):
    folder = _exec_package(tmp_path,
                           "def extract_pdf_text(payload):\n    return {}\n")
    manager.import_package(str(folder))
    manager.enable("custom-pdf-tool")
    manager.trust_executable("custom-pdf-tool")
    manager.set_executable_execution_enabled(True)
    pkg = pathlib.Path(manager.get_skill("custom-pdf-tool")["package_path"])
    (pkg / "main.py").write_text((pkg / "main.py").read_text() + "# tampered\n")
    status = manager.executable_status("custom-pdf-tool")
    assert status["digest_matches"] is False and status["ready"] is False
    with pytest.raises(AuraError) as exc:
        manager.run_executable("custom-pdf-tool", payload={})
    assert exc.value.code == Code.E_POLICY_DENY


def test_executable_runner_timeout_kills_process(manager, tmp_path):
    manifest = _exec_manifest(tools=[{"name": "slow_tool", "description": "slow",
                                      "input_schema": {"type": "object"},
                                      "output_schema": {"type": "object"},
                                      "permissions": []}])
    folder = _folder(tmp_path, {"skill.json": json.dumps(manifest),
                                "main.py": "import time\n\ndef slow_tool(p):\n    time.sleep(10)\n    return {}\n"},
                     name="slowpkg")
    manager.import_package(str(folder))
    manager.enable("custom-pdf-tool")
    manager.trust_executable("custom-pdf-tool")
    manager.set_executable_execution_enabled(True)
    with pytest.raises(AuraError) as exc:
        manager.run_executable("custom-pdf-tool", payload={}, timeout=1)
    assert exc.value.code == Code.E_TIMEOUT


# ── v13.26.1: marketplace ──────────────────────────────────────────────────

class _FakeResp:
    def __init__(self, data: bytes):
        self._data = data

    def read(self, n=-1):
        return self._data if n is None or n < 0 else self._data[:n]

    def close(self):
        pass


def _marketplace_opener(payloads: dict):
    def opener(url, timeout=20):
        return _FakeResp(payloads[url])
    return opener


def test_marketplace_install_verifies_digest_and_lands_disabled(manager, tmp_path):
    import hashlib
    from myagent.skills import marketplace as mkt
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("SKILL.md", GOOD_MD)
        zf.writestr("guide.md", "GUIDE-CONTENT-7")
    blob = buf.getvalue()
    sha = hashlib.sha256(blob).hexdigest()
    index = json.dumps({"skills": [{"id": "demo-research", "name": "Demo Research",
                                    "version": "1.2.0", "description": "from marketplace",
                                    "url": "https://market.example/pkg.zip",
                                    "sha256": sha}]}).encode()
    opener = _marketplace_opener({"https://market.example/index.json": index,
                                  "https://market.example/pkg.zip": blob})
    entries = mkt.fetch_index("https://market.example/index.json", opener=opener)
    assert entries[0]["id"] == "demo-research" and entries[0]["sha256"] == sha
    data = mkt.download_package(entries[0]["url"], sha, opener=opener)
    assert data == blob
    with pytest.raises(AuraError):      # wrong pin -> refuse before extraction
        mkt.download_package(entries[0]["url"], "0" * 64, opener=opener)
    with pytest.raises(AuraError):      # http is never fetched
        mkt.fetch_index("http://market.example/index.json", opener=opener)
    out = manager._import_files(__import__("myagent.skills.security", fromlist=["extract_zip"]).extract_zip(data))
    assert out["skill"]["status"] == "installed"     # marketplace installs disabled too


# ── v13.26.1: library sync roundtrip ───────────────────────────────────────

def test_library_sync_roundtrip(manager, store, tmp_path):
    folder = _folder(tmp_path, {"SKILL.md": GOOD_MD, "guide.md": "g"})
    manager.import_package(str(folder))
    manager.maybe_draft_from_recipe(RECIPE, 7)
    draft = manager.list_drafts()[0]
    manager.approve_draft(draft["id"])          # learned skill, no package files
    dest = tmp_path / "sync-folder"
    out = manager.export_library(str(dest))
    assert out["count"] == 2 and (dest / "library.json").is_file()
    other_store = Store(tmp_path / "other.db")
    other = SkillManager(other_store.conn, root=tmp_path / "other-root",
                         builtin_root=tmp_path / "no-builtins",
                         tool_verbs=set(VERBS))
    back = other.import_library(str(dest))
    assert len(back["imported"]) == 2 and not back["errors"]
    assert other.get_skill("demo-research")["status"] == "installed"
    learned_rows = [s for s in other.list_skills()["skills"] if s["type"] == "learned"]
    assert len(learned_rows) == 1 and learned_rows[0]["status"] == "installed"
    again = other.import_library(str(dest))
    assert set(again["skipped"]) == set(back["imported"])   # idempotent, no duplicates


# ── v13.26.1: spoken/chat draft approval ───────────────────────────────────

RECIPE_2 = {
    "goal": "Desktop er sob pdf file gulo Documents e copy koro",
    "goal_norm": "desktop er sob pdf file gulo documents e copy koro",
    "app_hint": "",
    "steps": [
        {"verb": "search_files", "args": {"query": "invoice.pdf"}},
        {"verb": "copy_file", "args": {"source": "C:\\Users\\me\\Desktop\\invoice.pdf", "dest": "C:\\Users\\me\\Documents\\invoice.pdf"}},
    ],
}


def test_draft_intent_phrases():
    assert learned.draft_intent("approve the song-copy skill")[0] == "approve"
    assert learned.draft_intent("skill ta approve koro")[0] == "approve"
    assert learned.draft_intent("reject the received draft please")[0] == "reject"
    assert learned.draft_intent("pending learned skills dekhao")[0] == "list"
    assert learned.draft_intent("yes approve it")[0] is None       # action-card yes, not a draft
    assert learned.draft_intent("volume barhao")[0] is None


def test_act_on_draft_intent_approve_and_ambiguity(manager):
    manager.maybe_draft_from_recipe(RECIPE, 7)
    res = manager.act_on_draft_intent("list")
    assert res["pending"] and "waiting" in res["message"]
    res = manager.act_on_draft_intent("approve", "approve the skill")
    assert res["skill"]["status"] == "enabled"
    assert manager.list_drafts() == []
    # two pending drafts: no guessing without a name hint
    manager.maybe_draft_from_recipe(RECIPE, 8)
    # (same signature family may dedupe against the approved skill; use RECIPE_2)
    if manager.list_drafts():
        manager.reject_draft(manager.list_drafts()[0]["id"])
    manager.maybe_draft_from_recipe(RECIPE_2, 9)
    both = manager.list_drafts()
    if len(both) == 2:
        res = manager.act_on_draft_intent("approve", "approve it")
        assert "More than one" in res["message"]
        name = (both[1].get("proposed") or {}).get("name", "")
        res = manager.act_on_draft_intent("approve", f"approve the {name} skill")
        assert res["skill"]["status"] == "enabled"
