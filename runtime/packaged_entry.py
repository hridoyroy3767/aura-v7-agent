"""Frozen-executable entry point for the packaged AURA runtime sidecar."""
import asyncio
import logging
import os
from pathlib import Path

from myagent.api.server import bridge_for_host, serve
from myagent.policy.policy import PolicyEngine
from myagent.providers.router import GeminiProvider, GrokProvider, Router
from myagent.runtime import Runtime
from myagent.storage.db import Store


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    data_dir = Path(os.environ.get("AURA_HOME", Path.home() / ".aura"))
    data_dir.mkdir(parents=True, exist_ok=True)
    runtime = Runtime(
        router=Router([GeminiProvider(), GrokProvider()]),
        store=Store(data_dir / "aura.db"),
        engine=PolicyEngine(),
    )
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
    for module in ("pywinauto", "winsdk"):
        try:
            importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001 — any import failure is a failure
            failed.append(f"{module}: {exc}")
    if failed:
        for line in failed:
            print(f"SELFTEST FAIL {line}", flush=True)
        return 1
    print("SELFTEST OK: pywinauto, winsdk", flush=True)
    return 0


if __name__ == "__main__":
    if os.environ.get("AURA_SELFTEST") == "1":
        raise SystemExit(selftest())
    main()
