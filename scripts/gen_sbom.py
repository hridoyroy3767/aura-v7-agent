#!/usr/bin/env python3
"""P7 — SBOM. What is actually in the build, generated rather than asserted.

    python3 scripts/gen_sbom.py > SBOM.json

Two parts, both read from the files on disk:
  * python   — the runtime's imports that are third-party, plus the pinned install list if present
  * node     — every production dependency in apps/desktop/package.json with its resolved version

It is a JSON document with a fixed shape (a small CycloneDX 1.5 subset), not a narrative.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
STDLIB = set(sys.stdlib_module_names) | {"myagent", "installer"}


def python_imports() -> dict[str, set[str]]:
    """module → source files that import it; ignore tests and local build/cache trees."""
    found: dict[str, set[str]] = {}
    ignored_dirs = {"node_modules", "__pycache__", ".venv", ".pytest_cache", ".cache",
                    ".cargo", ".rustup", ".npm", ".local", "target", "dist", "build", "tests"}
    source_roots = ("agent", "apps", "installer", "runtime", "scripts")
    for source_root in source_roots:
        for path in (ROOT / source_root).rglob("*.py"):
            if any(part in ignored_dirs for part in path.parts):
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            for match in re.finditer(r"^\s*(?:from|import)\s+([A-Za-z_][A-Za-z0-9_]*)", text, re.M):
                name = match.group(1)
                if name in STDLIB or name.startswith("_"):
                    continue
                # Canonical separators keep the committed SBOM byte-for-byte stable on Windows/Linux.
                found.setdefault(name, set()).add(path.relative_to(ROOT).as_posix())
    return found


def pip_freeze() -> dict[str, str]:
    """Use the checked-in lock for reproducibility; never report unrelated host packages."""
    lock = ROOT / "requirements.lock"
    if lock.exists():
        out: dict[str, str] = {}
        for raw in lock.read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or line.startswith("-") or "==" not in line:
                continue
            name, version = line.split("==", 1)
            # Strip any platform marker ("; sys_platform == ...") from the version.
            out[name.strip().lower().replace("_", "-")] = version.split(";", 1)[0].strip()
        return out
    # Backward-compatible fallback for an un-locked checkout; such an SBOM is environment-specific.
    import importlib.metadata as md
    return {
        (dist.metadata.get("Name") or "").lower().replace("_", "-"): dist.version
        for dist in md.distributions() if dist.metadata.get("Name")
    }


def node_deps() -> list[dict]:
    pkg = ROOT / "apps" / "desktop" / "package.json"
    lock = ROOT / "apps" / "desktop" / "package-lock.json"
    deps: dict[str, str] = {}
    if pkg.exists():
        d = json.loads(pkg.read_text(encoding="utf-8"))
        deps.update({k: v for k, v in (d.get("dependencies") or {}).items()})
    if lock.exists():
        try:
            packages = json.loads(lock.read_text(encoding="utf-8")).get("packages", {})
            for name in list(deps):
                entry = packages.get(f"node_modules/{name}", {})
                deps[name] = entry.get("version", deps[name])
        except ValueError:
            pass
    return [{"name": k, "version": v} for k, v in sorted(deps.items())]


def main() -> int:
    imports = python_imports()
    used = sorted(imports)
    doc = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "component": {"type": "application", "name": "AURA", "version": "13.26.21"},
            "tools": [{"vendor": "aura", "name": "scripts/gen_sbom.py"}],
        },
        "components": [
            {"type": "library", "name": name, "group": "python", "version": pips.get(name.lower(), "unpinned"),
             "properties": [{"name": "used_by", "value": ", ".join(sorted(imports[name]))[:400]}]}
            for name in used
        ] + [
            {"type": "library", "name": d["name"], "group": "npm", "version": d["version"]}
            for d in node_deps()
        ],
        "x-notes": {
            "python_third_party": used,
            "unpinned": [n for n in used if n.lower() not in pips],
            "generated_from": ["source Python imports (excluding tests/build caches)", "requirements.lock",
                               "apps/desktop/package.json", "apps/desktop/package-lock.json"],
        },
    }
    json.dump(doc, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    return 0


pips = pip_freeze()
if __name__ == "__main__":
    raise SystemExit(main())
