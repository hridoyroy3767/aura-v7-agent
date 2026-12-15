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


if __name__ == "__main__":
    main()
