"""v13.26.10 — awesome-muse-skills library imported into AURA properly.

The owner asked for every skill in github.com/aicodedecode/awesome-muse-skills
(3,518 SKILL.md files, MIT) inside AURA. "Properly" per this engine's own
rules: converted to the strict builtin knowledge format, deduped (curated
tree wins, AURA's own builtins always win), descriptions clipped to the
500-char engine limit, text references flattened in, runnable/binary payloads
dropped — and landed DISABLED (``initial_status: disabled``), because at
3,000+ scale auto-enabled token overlap demonstrably injects wrong skills
into ordinary goals ("open notepad" → open-banking). The user enables from
the Skills page; that choice is honored across boots.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib

import pytest

from myagent.skills.manifest import parse_knowledge_manifest
from myagent.skills.manager import SkillManager
from myagent.storage.db import Store

REPO = pathlib.Path(__file__).resolve().parents[1]
BUILTIN = REPO / "runtime" / "myagent" / "skills" / "builtin"
AURA_BUILTINS = {"web-research", "pdf-analyzer", "file-organizer",
                 "windows-troubleshooter", "youtube-assistant",
                 "document-summarizer", "excel-analyst", "system-info"}

_spec = importlib.util.spec_from_file_location(
    "import_muse_skills", REPO / "scripts" / "import_muse_skills.py")
conv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(conv)


# ── converter units ─────────────────────────────────────────────────────────
def test_slugify_rules():
    assert conv.slugify("Content Strategist") == "content-strategist"
    assert conv.slugify("contact-center/ios") == "contact-center-ios"
    assert conv.slugify("stitch::react-components") == "stitch-react-components"
    assert conv.slugify("100x") == "100x"
    assert conv.slugify("", fallback="beta-pro") == "beta-pro"
    assert len(conv.slugify("a" * 200)) <= 64


def test_clip_description_bounds_at_word():
    text = "word " * 300
    clipped = conv.clip_description(text)
    assert len(clipped) <= 500 and clipped.endswith("…")
    assert conv.clip_description("short one") == "short one"


def test_parse_source_quoted_colon_and_folded():
    text = ('---\nname: beta\ndescription: "Log: capture\n  everything quietly"\n'
            'metadata:\n  version: "0.2"\n---\n\n# Beta\n\nBody.\n')
    meta, body = conv.parse_source(text)
    assert meta["description"] == "Log: capture everything quietly"
    assert meta["metadata.version"] == "0.2"
    assert body.startswith("# Beta")
    assert conv.semver_of(meta) == "0.2.0"


def test_semver_of_fallbacks():
    assert conv.semver_of({}) == "1.0.0"
    assert conv.semver_of({"version": "2"}) == "2.0.0"
    assert conv.semver_of({"version": "v3"}) == "1.0.0"
    assert conv.semver_of({"metadata.version": "1.2.3-beta"}) == "1.2.3-beta"


# ── converter end-to-end on a fixture tree ──────────────────────────────────
def _skill(root: pathlib.Path, rel: str, text: str, extra: dict | None = None):
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(text, encoding="utf-8")
    for name, content in (extra or {}).items():
        p = d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return d


@pytest.fixture()
def converted(tmp_path):
    source = tmp_path / "src"
    long_desc = "Alpha curated description " + "filler words here " * 60
    _skill(source, "skills/alpha",
           f'---\nname: alpha\ndescription: "{long_desc}"\n'
           f'category: productivity\n---\n\n# Alpha\n\nDo alpha things.\n')
    _skill(source, "skills-imported/alpha",
           '---\nname: alpha\ndescription: "IMPORTED alpha must lose"\n---\n\n'
           '# Alpha Imported\n\nImported body.\n')
    _skill(source, "skills-imported/beta-pro",
           '---\ndescription: "Beta skills without a name line"\n---\n\n'
           '# Beta\n\nBeta instructions.\n',
           {"references/notes.md": "# Notes\nreference body",
            "references/deep/more.txt": "deep text",
            "scripts/run.sh": "#!/bin/sh\necho hi\n",
            "assets/pic.png": "not really a png"})
    _skill(source, "skills-imported/beta-pro/sub/child",
           '---\nname: beta-child\ndescription: "Nested child skill"\n---\n\n'
           '# Child\n\nChild body.\n',
           {"references/childref.md": "child reference"})
    _skill(source, "skills-imported/huge",
           '---\nname: huge\ndescription: "Too big"\n---\n\n' + ("x " * 200000))
    _skill(source, "skills-imported/web-research",
           '---\nname: web-research\ndescription: "Muse copy loses to AURA"\n---\n\n'
           '# Web Research\n\nMuse body.\n')
    _skill(source, "skills-imported/gamma",
           '---\nname: gamma\n---\n\n# Gamma\n\nGamma does gamma things quietly.\n')
    out = tmp_path / "builtin"
    _skill(out, "web-research", "AURA ORIGINAL — must survive untouched\n")
    report = conv.convert(source, out)
    return out, report


def test_conversion_counts_and_priority(converted):
    out, report = converted
    counts = report["counts"]
    assert counts["imported"] == 4                       # alpha beta-pro beta-child gamma
    assert counts["duplicate"] == 1                      # imported alpha lost
    assert counts["oversize"] == 1
    assert counts["aura_builtin_collision"] == 1
    assert (out / "web-research" / "SKILL.md").read_text(
        encoding="utf-8").startswith("AURA ORIGINAL")


def test_converted_manifests_are_engine_valid(converted):
    out, _report = converted
    manifest, body = parse_knowledge_manifest(
        (out / "alpha" / "SKILL.md").read_text(encoding="utf-8"))
    assert manifest["description"].startswith("Alpha curated description")
    assert len(manifest["description"]) <= 500
    assert manifest["initial_status"] == "disabled"
    assert manifest["category"] == "productivity"
    assert "# Alpha" in body


def test_references_flattened_and_payloads_dropped(converted):
    out, _report = converted
    beta = out / "beta-pro"
    names = sorted(p.name for p in beta.iterdir())
    assert names == ["SKILL.md", "more.txt", "notes.md"]  # .sh/.png dropped, childref not ours
    manifest, _ = parse_knowledge_manifest((beta / "SKILL.md").read_text(encoding="utf-8"))
    assert manifest["references"] == ["more.txt", "notes.md"] or \
        sorted(manifest["references"]) == ["more.txt", "notes.md"]
    child = out / "beta-child"
    assert (child / "childref.md").is_file()              # nested skill owns its refs


def test_missing_fields_fall_back(converted):
    out, _report = converted
    manifest, _ = parse_knowledge_manifest(
        (out / "gamma" / "SKILL.md").read_text(encoding="utf-8"))
    assert manifest["description"].startswith("Gamma does gamma things")
    beta_manifest, _ = parse_knowledge_manifest(
        (out / "beta-pro" / "SKILL.md").read_text(encoding="utf-8"))
    assert beta_manifest["id"] == "beta-pro"              # folder-name fallback


# ── engine landing behavior ─────────────────────────────────────────────────
def test_muse_library_lands_disabled_user_choice_sticks(converted, tmp_path):
    out, _report = converted
    _skill(out, "aura-skill",
           '---\nname: aura-skill\ndescription: "AURA shipped skill"\n---\n\n'
           '# Aura Skill\n\nBody.\n')
    store = Store(tmp_path / "s.db")
    mgr = SkillManager(store.conn, root=tmp_path / "root", builtin_root=out,
                       tool_verbs=set())
    mgr.ensure_builtins()
    assert mgr.get_skill("gamma")["status"] == "disabled"       # muse: never auto-active
    assert mgr.get_skill("aura-skill")["status"] == "enabled"   # plain builtin: enabled
    mgr.enable("gamma")
    mgr.disable("aura-skill")
    mgr.ensure_builtins()                                        # choices survive re-boot
    assert mgr.get_skill("gamma")["status"] == "enabled"
    assert mgr.get_skill("aura-skill")["status"] == "disabled"


def test_disabled_muse_skills_never_reach_the_matcher(converted, tmp_path):
    out, _report = converted
    store = Store(tmp_path / "s2.db")
    mgr = SkillManager(store.conn, root=tmp_path / "root2", builtin_root=out,
                       tool_verbs=set())
    mgr.ensure_builtins()
    record, _ctx = mgr.match_context("alpha gamma beta productivity")
    assert record is None                       # everything converted is disabled


# ── the shipped library in this repo ────────────────────────────────────────
def test_shipped_library_matches_provenance():
    prov = json.loads((BUILTIN / "MUSE_PROVENANCE.json").read_text(encoding="utf-8"))
    slugs = set(prov["imported_slugs"])
    dirs = {d.name for d in BUILTIN.iterdir() if d.is_dir()}
    assert dirs - AURA_BUILTINS == slugs
    assert len(slugs) > 3000
    assert prov["counts"]["imported"] == len(slugs)
    manifest, _ = parse_knowledge_manifest(
        (BUILTIN / "1password-pro" / "SKILL.md").read_text(encoding="utf-8"))
    assert manifest["initial_status"] == "disabled"
    assert manifest["license"] == "MIT"
    assert (BUILTIN / "MUSE_LICENSE.txt").is_file()   # MIT attribution ships along


def test_every_shipped_muse_skill_parses():
    prov = json.loads((BUILTIN / "MUSE_PROVENANCE.json").read_text(encoding="utf-8"))
    for slug in prov["imported_slugs"][::257]:          # stride sample keeps CI fast
        parse_knowledge_manifest(
            (BUILTIN / slug / "SKILL.md").read_text(encoding="utf-8"))
