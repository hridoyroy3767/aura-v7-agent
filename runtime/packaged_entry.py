"""Frozen-executable entry point for the packaged AURA runtime sidecar.

The real backends are wired by `myagent.wiring` (the composition root) — this
file only boots the server and reports what was wired.
"""
import asyncio
import logging
import os
import sys

from myagent.api.server import bridge_for_host, serve
from myagent.wiring import build_runtime


def main() -> None:
    # v13.4 field fix (runtime.log 2026-12-24): the log carried 121k lines with
    # NO timestamps and no levels — an 8 MB file where "recent" and "three
    # versions ago" were indistinguishable. asctime + levelname + logger name,
    # so the next field log can be read like a timeline.
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # v13.10: announce who is starting, with which version and which pid — the
    # user's runtime.log interleaved lines from several builds with no way to
    # tell which was which ("is this line from today or three versions ago?").
    from myagent import __version__
    from myagent.session_log import start_session_log, stop_session_log
    # v13.26.4: one log file per session (start -> stop), in AURA_HOME/logs.
    start_session_log()
    logging.info("AURA runtime v%s starting (pid %d, Python %s)",
                 __version__, os.getpid(), sys.version.split()[0])
    try:
        _run_packaged()
    finally:
        stop_session_log()


def _run_packaged() -> None:
    runtime, report = build_runtime()
    print(f"wiring: {report.summary()}", flush=True)
    bridge = runtime.wire(bridge_for_host())

    async def run_server() -> None:
        server = await serve(bridge)
        async with server:
            await server.serve_forever()

    asyncio.run(run_server())


def selftest() -> int:
    """Frozen-bundle smoke check (AURA_SELFTEST=1): the Windows providers must
    import *inside the built exe*, not merely on the host interpreter.

    CI runs this right after PyInstaller so "the file exists" becomes "the file
    actually contains pywinauto/winsdk". Any import failure exits non-zero.
    """
    import importlib

    failed = []
    for module in ("pywinauto", "winsdk", "mss", "PIL", "imageio_ffmpeg",
                   "psutil", "comtypes", "pycaw", "pygetwindow", "certifi"):
        try:
            importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001 — any import failure is a failure
            failed.append(f"{module}: {exc}")
    if failed:
        for line in failed:
            print(f"SELFTEST FAIL {line}", flush=True)
        return 1
    print("SELFTEST OK: all runtime modules import inside the exe", flush=True)
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--skill-runner":
        # v13.26.1 — frozen executable-skill runner: the sidecar exe doubles
        # as the restricted subprocess host (see skills/runner.py).
        from myagent.skills.runner import main as _runner_main
        raise SystemExit(_runner_main(sys.argv[2:]))
    if os.environ.get("AURA_SELFTEST") == "1":
        raise SystemExit(selftest())
    main()
