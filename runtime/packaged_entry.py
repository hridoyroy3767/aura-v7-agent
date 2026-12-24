"""Frozen-executable entry point for the packaged AURA runtime sidecar.

The real backends are wired by `myagent.wiring` (the composition root) — this
file only boots the server and reports what was wired.
"""
import asyncio
import logging
import os
import sys
from pathlib import Path

from myagent.api.server import bridge_for_host, serve
from myagent.wiring import build_runtime


def _browser_path_setup() -> None:
    """Point Playwright at the Chromium shipped next to the installed app
    (v9.3). Frozen exe lives at <install>/runtime/aura-runtime.exe and the
    installer drops the browser at <install>/ms-playwright; dev machines keep
    playwright's own default cache (`python -m playwright install chromium`)."""
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return
    here = Path(sys.executable).resolve().parent
    for cand in (here.parent / "ms-playwright", here / "ms-playwright"):
        if cand.is_dir():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(cand)
            return


def main() -> None:
    # v13.4 field fix (runtime.log 2026-12-24): the log carried 121k lines with
    # NO timestamps and no levels — an 8 MB file where "recent" and "three
    # versions ago" were indistinguishable. asctime + levelname + logger name,
    # so the next field log can be read like a timeline.
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    _browser_path_setup()
    # v13.10: announce who is starting, with which version and which pid — the
    # user's runtime.log interleaved lines from several builds with no way to
    # tell which was which ("is this line from today or three versions ago?").
    from myagent import __version__
    logging.info("AURA runtime v%s starting (pid %d, Python %s)",
                 __version__, os.getpid(), sys.version.split()[0])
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
    _browser_path_setup()
    for module in ("pywinauto", "winsdk", "mss", "PIL", "imageio_ffmpeg",
                   "psutil", "comtypes", "pycaw", "pygetwindow", "certifi",
                   "playwright"):
        try:
            importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001 — any import failure is a failure
            failed.append(f"{module}: {exc}")
    if os.environ.get("AURA_SELFTEST_BROWSER") == "1":
        # v9.3 — the OWNED browser must actually launch inside the frozen exe:
        # driver + Chromium together, not merely `import playwright`.
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                # channel='chromium' matches the shipped slim bundle: the full
                # chromium's headless mode, with no headless-shell present.
                browser = pw.chromium.launch(headless=True, channel="chromium")
                browser.close()
            print("SELFTEST OK: owned browser launches inside the exe", flush=True)
        except Exception as exc:  # noqa: BLE001 — a launch failure is a failure
            failed.append(f"playwright-launch: {exc}")
    if failed:
        for line in failed:
            print(f"SELFTEST FAIL {line}", flush=True)
        return 1
    print("SELFTEST OK: all runtime modules import inside the exe", flush=True)
    return 0


if __name__ == "__main__":
    if os.environ.get("AURA_SELFTEST") == "1":
        raise SystemExit(selftest())
    main()
