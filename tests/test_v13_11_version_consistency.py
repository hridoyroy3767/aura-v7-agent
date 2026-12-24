"""v13.10.0 — the user asked for the version to be visible: in the install FILE
name and in the app itself ("ভার্সন এড কর — কত ভার্সন চলে"). This pins every
place a version is written so they can never silently disagree again: the
Tauri bundle name, Cargo, npm, the runtime, the SBOM and the in-app About all
say the same number, and the About page names the exact install file.
"""
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _conf_version() -> str:
    return json.loads((ROOT / "apps/desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))["version"]


def test_every_version_source_agrees():
    v = _conf_version()
    assert re.fullmatch(r"\d+\.\d+\.\d+", v), v
    cargo = (ROOT / "apps/desktop/src-tauri/Cargo.toml").read_text(encoding="utf-8")
    assert f'version = "{v}"' in cargo
    npm = json.loads((ROOT / "apps/desktop/package.json").read_text(encoding="utf-8"))["version"]
    assert npm == v
    lock = json.loads((ROOT / "apps/desktop/package-lock.json").read_text(encoding="utf-8"))
    assert lock["version"] == v and lock["packages"][""]["version"] == v
    init = (ROOT / "runtime/myagent/__init__.py").read_text(encoding="utf-8")
    assert f'__version__ = "{v}"' in init
    sbom = json.loads((ROOT / "SBOM.json").read_text(encoding="utf-8"))
    assert sbom["metadata"]["component"]["version"] == v
    gen = (ROOT / "scripts/gen_sbom.py").read_text(encoding="utf-8")
    assert f'"version": "{v}"' in gen


def test_the_desktop_bridge_reports_the_same_version():
    v = _conf_version()
    shim = (ROOT / "apps/desktop/src/gen1/lib/shim.ts").read_text(encoding="utf-8")
    assert f"version: '{v}', platform:" in shim           # bridge.info()
    assert f"app: {{ version: '{v}'" in shim               # System Status app line
    backend = (ROOT / "apps/desktop/src/bridge/backend.ts").read_text(encoding="utf-8")
    assert f"version: '{v}', health," in backend


def test_about_page_names_the_exact_install_file():
    src = (ROOT / "apps/desktop/src/gen1/pages/settings.tsx").read_text(encoding="utf-8")
    assert "AURA · v{i.version}" in src
    assert "Installer file for this version: AURA_{i.version}_x64-setup.exe" in src


def test_installer_workflow_keeps_the_old_fixed_links_alive():
    src = (ROOT / ".github/workflows/windows-installer.yml").read_text(encoding="utf-8")
    assert 'AURA_0.1.0_x64-setup.exe' in src                # legacy names re-uploaded
    assert "gh release upload $tag $legacyExe --clobber" in src
    assert "gh release edit $tag --title" in src           # release page shows the version
