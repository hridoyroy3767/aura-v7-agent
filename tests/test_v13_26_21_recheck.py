"""v13.26.21 — A-Z recheck leftovers fixed before the exe build:

- the data-folder preview fallback no longer poses as a path
  ('AURA data folder (per-user)' is gone from the shim; the installed app
  always shows the real probed path, previews now say so honestly);
- the production CSP no longer allows the Vite dev origin
  (localhost:5180) — it lives only in devCsp for `tauri dev`.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

ROOT = Path(__file__).resolve().parents[1]


def test_no_per_user_placeholder_in_shim():
    shim = (ROOT / "apps/desktop/src/gen1/lib/shim.ts").read_text(encoding="utf-8")
    assert "(per-user)" not in shim
    assert "exact path in the desktop app" in shim


def test_production_csp_has_no_dev_origin():
    conf = json.loads((ROOT / "apps/desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
    security = conf["app"]["security"]
    assert "localhost:5180" not in security["csp"]
    assert "localhost:5180" in security["devCsp"]
    assert conf["build"]["devUrl"] == "http://localhost:5180"
