"""Offline dev runtime — so the React UI can be driven by the *real* Python gate, not the mock.

This is not a product surface. It exists because a UI verified only against a fake proves
nothing: `apps/desktop` calls this over a Unix socket through the same `Bridge`, the same
token, the same envelope and the same PolicyEngine the shipped app uses.

What it does that the mock cannot:
  * the plan comes from the planner + provider router (a fixture here — no keys needed)
  * every R2+ step is gated by `PolicyEngine`, minted into an approval, and executed by
    `Executor` against real files in a sandbox directory
  * refusals come from the same `Code` enum the Rust host maps

Run standalone:   python3 runtime/myagent/api/devserver.py --dir /tmp/aura_dev
The UI's vite config spawns it automatically (`npm run dev`).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import pathlib
import sys

if __package__ in (None, ""):                                # run as a plain script
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
    from myagent.api.ipc import Bridge, error_reply
    from myagent.api.server import serve
    from myagent.policy.policy import PolicyEngine
    from myagent.providers.router import FixtureProvider, Router
    from myagent.runtime import Runtime
    from myagent.storage.db import Store, Vault
    from myagent.tools.browser import Browser, PlaywrightBackend
    from myagent.tools.executor import Executor
else:
    from .ipc import Bridge, error_reply
    from .server import serve
    from ..policy.policy import PolicyEngine
    from ..providers.router import FixtureProvider, Router
    from ..runtime import Runtime
    from ..storage.db import Store, Vault
    from ..tools.browser import Browser, PlaywrightBackend
    from ..tools.executor import Executor

log = logging.getLogger("aura.devserver")

#: The demo plan. One recorded completion, three verbs, so the UI has something honest to show
#: on first run: a read (ALLOW), a write (CONFIRM) and no shell anywhere.
DEMO_PLAN = {
    "steps": [
        {"verb": "read_file", "args": {"path": "~/Documents/notes.txt"}, "why": "read the notes"},
        {"verb": "write_file", "args": {"path": "~/Documents/summary.md", "content": "Summary — three paragraphs"},
         "why": "write the summary"},
    ]
}

#: A second recorded completion: draft (R1, runs) → send (R4, needs the human). Useful for
#: seeing the two-step messaging rule in the UI; still no real network backend is attached.
#: Note: `draft_id` here is a placeholder — a recorded plan cannot know the id the previous
#: step will mint, so that step is refused at execution, by design, not faked.
DEMO_MAIL_PLAN = {
    "steps": [
        {"verb": "draft_message", "args": {"channel": "mail", "target": "rafiq@example.com",
                                           "body": "Summary — three paragraphs"}, "why": "prepare the draft"},
        {"verb": "send_message", "args": {"draft_id": "d_DRAFT"}, "why": "send it"},
    ]
}


def _seed(workdir: pathlib.Path) -> pathlib.Path:
    """Create the sandbox files the demo plan refers to. Never touches the real home."""
    docs = workdir / "Documents"
    docs.mkdir(parents=True, exist_ok=True)
    notes = docs / "notes.txt"
    if not notes.exists():
        notes.write_text("Notes — first paragraph\nsecond paragraph\nthird paragraph\n", encoding="utf-8")
    fixture = workdir / "plan.json"
    fixture.write_text(json.dumps({"text": json.dumps(DEMO_PLAN, ensure_ascii=False),
                                   "model": "recorded", "ms": 0}, ensure_ascii=False), encoding="utf-8")
    return fixture


def build(workdir: pathlib.Path, *, plan_file: pathlib.Path | None = None,
          browser_backend=None, browser_guard=None):
    """Wire a real Runtime over a throwaway sandbox. Returns (bridge, runtime)."""
    workdir = workdir.resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    fixture = plan_file or _seed(workdir)
    docs = workdir / "Documents"

    # PolicyEngine gets the sandbox as the allow-root: "~/..." in the fixture is expanded
    # against the sandbox, never the developer's real Documents folder.
    eng = PolicyEngine(allow_roots=(docs,))
    store = Store(workdir / "aura.db", vault=Vault(b"d" * 32))
    ex = Executor(engine=eng, trash_dir=workdir / "trash",
                  browser=Browser(backend=browser_backend, **({"host_guard": browser_guard} if browser_guard else {})))
    rt = Runtime(router=Router([FixtureProvider(fixture)]), store=store, engine=eng, executor=ex)
    bridge = rt.wire(Bridge())
    return bridge, rt


# ── dev-only HTTP face ────────────────────────────────────────────────────────
# A browser cannot open a Unix socket, so the dev server also speaks HTTP on loopback for the
# Vite proxy to forward to. It is loopback-only, it is *not* part of the product, and it
# exposes the session token on GET /session-token — which is exactly why it is never started
# unless the operator asked for it with --http-port.
_DEV_HTTP = False


async def _http_reply(writer: asyncio.StreamWriter, status: str, body: dict) -> None:
    payload = json.dumps(body, ensure_ascii=False).encode()
    writer.write(f"HTTP/1.1 {status}\r\ncontent-type: application/json; charset=utf-8\r\n"
                 f"content-length: {len(payload)}\r\ncache-control: no-store\r\n"
                 f"connection: close\r\n\r\n".encode() + payload)
    await writer.drain()


async def _http_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                       bridge: Bridge, token: str) -> None:
    try:
        head = await reader.readuntil(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        method, path, *_ = lines[0].split(" ")
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        body = b""
        if "content-length" in headers:
            n = int(headers["content-length"])
            if n > 1_000_000:
                await _http_reply(writer, "413 Payload Too Large",
                                  {"v": 7, "id": "0", "ok": False,
                                   "error": {"code": "E_PAYLOAD_TOO_LARGE", "retryable": False}})
                return
            body = await reader.readexactly(n)

        if method == "GET" and path == "/session-token":
            await _http_reply(writer, "200 OK", {"token": token, "dev": True})
            return
        if method == "POST" and path == "/ipc":
            try:
                env = json.loads(body or b"{}")
                reply = await bridge.call(env)
            except Exception as exc:                  # never leak a traceback to the browser
                reply = error_reply("0", exc, op=env.get("op") if isinstance(env, dict) else None)
            await _http_reply(writer, "200 OK", reply)
            return
        await _http_reply(writer, "404 Not Found", {"ok": False, "error": {"code": "E_NOT_FOUND"}})
    except (asyncio.IncompleteReadError, ConnectionError, ValueError):
        pass
    finally:
        writer.close()


async def serve_http(bridge: Bridge, token: str, port: int) -> asyncio.AbstractServer:
    """Loopback-only HTTP for the dev preview. Never bind this to 0.0.0.0."""
    global _DEV_HTTP
    _DEV_HTTP = True
    log.warning("DEV HTTP on 127.0.0.1:%s — exposes the session token, never ship this", port)
    return await asyncio.start_server(lambda r, w: _http_client(r, w, bridge, token),
                                      host="127.0.0.1", port=port)


def _home() -> pathlib.Path:
    return pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura"))


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=None, help="sandbox directory (default: $AURA_HOME/dev)")
    ap.add_argument("--socket", default=None, help="unix socket path")
    ap.add_argument("--plan", default=None, help="recorded plan json to replay")
    ap.add_argument("--http-port", type=int, default=0,
                    help="loopback HTTP for the dev preview (exposes the token; dev only)")
    ap.add_argument("--browser", action="store_true",
                    help="attach the real Playwright backend (headless) to the executor")
    ap.add_argument("--allow-local-hosts", action="store_true",
                    help="relax the host guard to allow loopback (dev demos against a local page)")
    args = ap.parse_args()

    workdir = (pathlib.Path(args.dir) if args.dir else (_home() / "dev")).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    # Playwright looks for its downloaded browsers under $HOME/.cache. The line below fakes HOME
    # for the sandbox, which hides them — so pin the cache where it was actually found first.
    if args.browser and "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
        found = pathlib.Path.home() / ".cache" / "ms-playwright"
        if found.is_dir():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(found)
    # "~/..." in a recorded plan must land in the sandbox, not in the real home directory.
    os.environ["HOME"] = str(workdir)
    sock = pathlib.Path(args.socket) if args.socket else (_home() / "runtime.sock")
    sock.parent.mkdir(parents=True, exist_ok=True)

    be = None
    if args.browser:
        be = PlaywrightBackend(headless=True)
    guard = (lambda url: (True, "")) if args.allow_local_hosts else None
    bridge, _rt = build(workdir, plan_file=pathlib.Path(args.plan) if args.plan else None,
                        browser_backend=be, browser_guard=guard)

    # the token goes to a 0600 file; nothing about it is printed
    tok = sock.parent / "session.token"
    tok.write_text(bridge.token.value, encoding="utf-8")
    tok.chmod(0o600)

    server = await serve(bridge, sock)
    log.info("dev runtime up dir=%s socket=%s", workdir, sock)
    if args.http_port:
        http = await serve_http(bridge, bridge.token.value, args.http_port)
        async with server, http:
            await server.serve_forever()
    else:
        async with server:
            await server.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
