#!/usr/bin/env python3
"""Import the awesome-muse-skills library into AURA's builtin knowledge skills.

Source (MIT, Copyright (c) 2026 Abhit Tomar):
https://github.com/aicodedecode/awesome-muse-skills

Each muse SKILL.md (loose YAML frontmatter + markdown body) is converted to
AURA's builtin knowledge format (the strict subset in
``runtime/myagent/skills/manifest.py``): slug id, description clipped to the
500-char engine limit, duplicates removed (the curated ``skills/`` tree wins
over ``skills-imported/``; AURA's own builtins always win), text references
flattened into the skill root, and runnable/binary payloads dropped —
knowledge skills carry instructions only; executable skills are a separate,
trust-gated channel in this engine.

Converted skills land in ``runtime/myagent/skills/builtin/<slug>/`` and are
registered by ``SkillManager.ensure_builtins`` as shipped builtins that land
DISABLED (``initial_status: disabled`` — the engine rule that imported things
never auto-activate; at 3,000+ community skills, auto-enabled token overlap
would inject wrong instructions into ordinary goals). The user enables any
skill from the Skills page; that choice is honored across boots. Provenance + the upstream MIT
license text are written next to them (``MUSE_PROVENANCE.json`` /
``MUSE_LICENSE.txt``) so the attribution travels with the copies.

Usage:
    git clone --depth 1 https://github.com/aicodedecode/awesome-muse-skills.git /tmp/awesome-muse-skills
    python3 scripts/import_muse_skills.py --source /tmp/awesome-muse-skills
    python3 scripts/import_muse_skills.py --source /tmp/awesome-muse-skills --clean   # re-import fresh
    python3 scripts/import_muse_skills.py --source /tmp/awesome-muse-skills --dry-run
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SOURCE_REPO = "https://github.com/aicodedecode/awesome-muse-skills"
TREES = ("skills", "skills-imported")          # priority order: curated first
TEXT_EXTS = {".md", ".txt"}
MAX_SKILL_MD = 256 * 1024
MAX_FILE = 5 * 1024 * 1024
MAX_PACKAGE = 20 * 1024 * 1024
MAX_REFS = 24          # per skill: injection budget is ~3 refs anyway, and the
                       # engine caps a package at 200 files (scan_folder)
MAX_DESC = 500
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
                       r"(?:-[0-9A-Za-z][0-9A-Za-z.-]*)?$")


def slugify(text: str, fallback: str = "skill") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(text).strip().lower()).strip("-")
    return s[:64].strip("-") or fallback


def _unquote(value: str) -> str:
    v = value.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        v = v[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    elif len(v) >= 2 and v[0] == "'" and v[-1] == "'":
        v = v[1:-1].replace("''", "'")
    return v.strip()


def parse_source(text: str) -> tuple[dict, str]:
    """Permissive muse frontmatter reader → (flat meta dict, body).

    Nested keys become dotted (``metadata.version``); indented continuation
    lines fold into the current value. Unknown shapes degrade to empty meta
    and the caller falls back to path/body-derived values.
    """
    if not text.startswith("---"):
        return {}, text.strip()
    lines = text.splitlines()
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text.strip()
    meta: dict[str, str] = {}
    cur: str | None = None
    for raw in lines[1:end]:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indented = raw[:1] in (" ", "\t")
        m = re.match(r"^(\s*)([A-Za-z0-9_-]+):\s*(.*)$", raw)
        if m and not indented:
            cur = m.group(2)
            meta[cur] = _unquote(m.group(3))
        elif m and cur:
            cur = f"{cur}.{m.group(2)}"
            meta[cur] = _unquote(m.group(3))
        elif indented and cur:
            meta[cur] = (meta.get(cur, "") + " " + raw.strip()).strip()
    # a folded quoted value only gains its closing quote on a later line —
    # strip the outer pair once folding is done
    for key, value in meta.items():
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            meta[key] = _unquote(value)
    body = "\n".join(lines[end + 1:]).strip()
    return meta, body


def clip_description(text: str, limit: int = MAX_DESC) -> str:
    """Collapse whitespace and clip to the engine limit at a word boundary."""
    t = re.sub(r"\s+", " ", str(text)).strip().strip("\"'")
    if len(t) <= limit:
        return t
    cut = t[:limit - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip() + "…"


def fm_value(value: str) -> str:
    """One-line plain scalar safe for AURA's tiny frontmatter subset."""
    v = re.sub(r"\s+", " ", str(value)).strip()
    while v[:1] in "[{#\"'":
        v = v[1:].lstrip()
    return v.strip().strip("\"'")


def semver_of(meta: dict) -> str:
    for key in ("version", "metadata.version"):
        v = str(meta.get(key) or "").strip()
        if SEMVER_RE.match(v):
            return v
        if re.fullmatch(r"\d+\.\d+", v):
            return v + ".0"
        if re.fullmatch(r"\d+", v):
            return v + ".0.0"
    return "1.0.0"


def title_of(body: str, slug: str) -> str:
    m = re.search(r"^#\s+(.+)$", body, re.M)
    if m:
        t = fm_value(m.group(1))[:120]
        if t:
            return t
    return slug


def description_fallback(body: str) -> str:
    """First prose paragraph of the body (headings/quotes skipped)."""
    para: list[str] = []
    for line in body.splitlines():
        s = line.strip()
        if not para and (not s or s.startswith("#") or s.startswith("---")):
            continue
        if not s:
            break
        if s.startswith(">"):
            s = s.lstrip("> ").strip()
        para.append(s)
    return " ".join(para)


def find_skill_roots(source: Path) -> list[tuple[int, Path, Path]]:
    """(tree_index, tree_base, skill_dir) for every SKILL.md, priority order."""
    found: list[tuple[int, Path, Path]] = []
    for ti, tree in enumerate(TREES):
        base = source / tree
        if not base.is_dir():
            continue
        for dp, _dn, fn in os.walk(base):
            if "SKILL.md" in fn:
                found.append((ti, base, Path(dp)))
    found.sort(key=lambda t: (t[0], len(str(t[2])), str(t[2])))
    return found


def collect_refs(root: Path, all_roots: set[Path]) -> tuple[list[Path], int, int]:
    """Text files belonging to this skill (nested sub-skills own their files)."""
    refs: list[Path] = []
    dropped = 0
    total = 0
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if (Path(dp) / d) not in all_roots]
        for name in fn:
            p = Path(dp) / name
            if p == root / "SKILL.md":
                continue
            try:
                size = p.stat().st_size
            except OSError:
                dropped += 1
                continue
            if p.suffix.lower() in TEXT_EXTS and size <= MAX_FILE:
                refs.append(p)
                total += size
            else:
                dropped += 1
    refs.sort(key=lambda p: str(p.relative_to(root)))
    return refs, dropped, total


def ref_output_name(p: Path, used: set[str]) -> str:
    stem, ext = os.path.splitext(p.name)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-") or "ref"
    cand = stem + ext.lower()
    name, n = cand, 2
    while name in used:
        name = f"{stem}-{n}{ext.lower()}"
        n += 1
    used.add(name)
    return name


def render_skill_md(*, slug, title, description, version, category,
                    keywords, references, body) -> str:
    lines = [
        "---",
        f"name: {slug}",
        f"title: {title}",
        f"description: {description}",
        f"version: {version}",
        f"category: {category}",
        "keywords: [" + ", ".join(keywords) + "]",
        "tools: []",
        "references: [" + ", ".join(references) + "]",
        "initial_status: disabled",
        "license: MIT",
        "---",
        "",
    ]
    return "\n".join(lines) + body.strip() + "\n"


def upstream_commit(source: Path) -> str:
    try:
        out = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"],
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or "unknown"
    except Exception:  # noqa: BLE001 — provenance garnish, never a gate
        return "unknown"


def convert(source: Path, out_root: Path, *, dry_run: bool = False,
            clean: bool = False, limit: int | None = None) -> dict:
    stats: collections.Counter = collections.Counter()
    imported: list[str] = []
    out_root.mkdir(parents=True, exist_ok=True)
    prov_path = out_root / "MUSE_PROVENANCE.json"
    old_slugs: set[str] = set()
    if prov_path.is_file():
        try:
            old_slugs = set(json.loads(prov_path.read_text(encoding="utf-8"))
                            .get("imported_slugs") or [])
        except Exception:  # noqa: BLE001 — a corrupt provenance just means no clean
            old_slugs = set()
    if clean and not dry_run:
        for slug in old_slugs:
            d = out_root / slug
            if d.is_dir():
                shutil.rmtree(d)
    aura_builtins = {d.name for d in out_root.iterdir() if d.is_dir()} - old_slugs
    if clean:
        aura_builtins -= old_slugs
    seen_muse: set[str] = set()
    roots = find_skill_roots(source)
    all_root_paths = {p for _ti, _base, p in roots}
    stats["candidates"] = len(roots)
    for ti, base, root in roots:
        if limit is not None and len(imported) >= limit:
            break
        md_path = root / "SKILL.md"
        try:
            raw = md_path.read_bytes()
        except OSError:
            stats["unreadable"] += 1
            continue
        if len(raw) > MAX_SKILL_MD:
            stats["oversize"] += 1
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            stats["undecodable"] += 1
            continue
        meta, body = parse_source(text)
        if not body.strip():
            stats["empty_body"] += 1
            continue
        rel = root.relative_to(base)
        path_slug = slugify("-".join(rel.parts), fallback=f"skill-{ti}")
        slug = slugify(meta.get("name") or "", fallback=path_slug)
        if slug in aura_builtins:
            stats["aura_builtin_collision"] += 1
            continue
        if slug in seen_muse:
            stats["duplicate"] += 1
            continue
        description = clip_description(meta.get("description") or "")
        if not description:
            description = clip_description(description_fallback(body))
        title = title_of(body, slug)
        if not description:
            description = clip_description(title)
        refs, dropped, refs_bytes = collect_refs(root, all_root_paths)
        if len(refs) > MAX_REFS:
            stats["refs_capped"] += len(refs) - MAX_REFS
            refs = refs[:MAX_REFS]
        if len(raw) + refs_bytes > MAX_PACKAGE:
            stats["package_too_large"] += 1
            continue
        category = slugify(meta.get("category") or "community",
                           fallback="community")[:60]
        kw_tokens = [t for t in slug.split("-") + category.split("-") if len(t) >= 2]
        keywords = list(dict.fromkeys(kw_tokens))[:24]
        seen_muse.add(slug)
        stats["refs_files"] += len(refs)
        stats["dropped_files"] += dropped
        if dry_run:
            imported.append(slug)
            stats["imported"] += 1
            continue
        dest = out_root / slug
        if dest.exists():                       # stale copy of an earlier import
            shutil.rmtree(dest)
        dest.mkdir(parents=True)
        used: set[str] = set()
        ref_names: list[str] = []
        for ref in refs:
            name = ref_output_name(ref, used)
            ref_names.append(name)
            shutil.copyfile(ref, dest / name)
        rendered = render_skill_md(
            slug=slug, title=title, description=description,
            version=semver_of(meta), category=category,
            keywords=keywords, references=ref_names, body=body)
        (dest / "SKILL.md").write_text(rendered, encoding="utf-8")
        imported.append(slug)
        stats["imported"] += 1
    report = {
        "source_repo": SOURCE_REPO,
        "upstream_commit": upstream_commit(source),
        "license": "MIT — Copyright (c) 2026 Abhit Tomar (see MUSE_LICENSE.txt)",
        "counts": dict(stats),
        "imported_slugs": sorted(imported),
    }
    if not dry_run:
        prov_path.write_text(json.dumps(report, indent=1, ensure_ascii=False),
                             encoding="utf-8")
        license_src = source / "LICENSE"
        note = (f"MIT License — Copyright (c) 2026 Abhit Tomar\n"
                f"Source: {SOURCE_REPO} at commit {report['upstream_commit']}\n"
                f"Imported into AURA as builtin knowledge skills by "
                f"scripts/import_muse_skills.py.\n\n")
        body_txt = ""
        if license_src.is_file():
            body_txt = license_src.read_text(encoding="utf-8", errors="replace")
        (out_root / "MUSE_LICENSE.txt").write_text(note + body_txt,
                                                   encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", default="/tmp/awesome-muse-skills",
                    help="path to a clone of awesome-muse-skills")
    ap.add_argument("--out", default=None,
                    help="builtin root (default: runtime/myagent/skills/builtin)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--clean", action="store_true",
                    help="remove previously imported muse skills first")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args(argv)
    source = Path(args.source)
    if not source.is_dir():
        print(f"source not found: {source}", file=sys.stderr)
        return 2
    repo_root = Path(__file__).resolve().parent.parent
    out = Path(args.out) if args.out else repo_root / "runtime/myagent/skills/builtin"
    report = convert(source, out, dry_run=args.dry_run, clean=args.clean,
                     limit=args.limit)
    print(json.dumps(report["counts"], indent=1, sort_keys=True))
    print(f"upstream commit: {report['upstream_commit']}")
    print(f"{'DRY-RUN' if args.dry_run else 'imported'}: "
          f"{report['counts'].get('imported', 0)} skills into {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
