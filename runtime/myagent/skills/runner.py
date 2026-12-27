"""Restricted executable-skill runner (v13.26.1) — standalone, stdlib only.

Invoked as a SEPARATE process by SkillManager.run_executable:

    python runner.py <package_dir> <entrypoint.py> <tool>   (payload JSON on stdin)
    aura-runtime --skill-runner <package_dir> <entrypoint.py> <tool>   (frozen)

Protocol: reads one JSON payload from stdin, imports the entrypoint module,
calls the declared tool function (``def <tool>(payload: dict)``) or a generic
``handle(tool, payload)``, and prints exactly one JSON line:
``{"ok": true, "result": <json>}`` or ``{"ok": false, "error": "..."}``.

Honesty boundary (never lie about this): a separate process with a scrubbed
environment and a timeout is NOT a sandbox. The skill code runs with the
user's OS privileges while it runs. That is why execution additionally
requires (a) the engine toggle ON in the Skills page and (b) a recorded trust
approval for the exact package digest — and why the UI says all of this
plainly before the user turns either on.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys
import traceback

MAX_PAYLOAD_BYTES = 256 * 1024
MAX_ERROR_CHARS = 500


def _emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _load_module(pkg_dir: pathlib.Path, entrypoint: str):
    entry = (pkg_dir / entrypoint).resolve()
    if pkg_dir.resolve() not in entry.parents:
        raise ValueError("entrypoint escapes the package directory")
    if not entry.is_file():
        raise FileNotFoundError(f"entrypoint not found: {entrypoint}")
    pkg_str = str(pkg_dir.resolve())
    if pkg_str not in sys.path:
        sys.path.insert(0, pkg_str)          # sibling imports inside the package
    spec = importlib.util.spec_from_file_location("aura_skill_entry", entry)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load entrypoint: {entrypoint}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["aura_skill_entry"] = module
    spec.loader.exec_module(module)
    return module


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        _emit({"ok": False, "error": "usage: runner.py <package_dir> <entrypoint> <tool>"})
        return 2
    pkg_dir, entrypoint, tool = pathlib.Path(argv[0]), argv[1], argv[2]
    try:
        raw = sys.stdin.buffer.read(MAX_PAYLOAD_BYTES + 1)
        if len(raw) > MAX_PAYLOAD_BYTES:
            raise ValueError("payload too large")
        payload = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(payload, dict):
            raise ValueError("payload must be a JSON object")
        module = _load_module(pkg_dir, entrypoint)
        fn = getattr(module, tool, None)
        if callable(fn):
            result = fn(payload)
        elif callable(getattr(module, "handle", None)):
            result = module.handle(tool, payload)
        else:
            raise AttributeError(f"entrypoint defines neither {tool}() nor handle()")
        # result must survive JSON round-trip (the manager re-parses anyway)
        result = json.loads(json.dumps(result, ensure_ascii=False))
        _emit({"ok": True, "result": result})
        return 0
    except Exception as exc:  # noqa: BLE001 — reported to the manager, never raised across the boundary
        detail = "".join(traceback.format_exception(
            type(exc), exc, exc.__traceback__, limit=3))
        _emit({"ok": False, "error": detail[-MAX_ERROR_CHARS:]})
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
