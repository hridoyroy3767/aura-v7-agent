"""The pipe the Tauri host talks to.

Windows uses a named pipe; everywhere else (dev, CI, this sandbox) a Unix socket at the same
path layout. Same envelope, same token, same deadline — only the transport differs.

Wire format: one JSON object per line, reply on the same connection.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import pathlib
import threading
import time
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any

from .ipc import DEFAULT_DEADLINE_MS, Bridge, SessionToken, error_reply

log = logging.getLogger("aura.ipc.server")

# The pipe worker's wait for one dispatch: the envelope's own deadline plus slack, so the
# runtime's designed E_TIMEOUT reply (ipc.py) always reaches the host first. A silent
# hang-up here reads on the host as E_RUNTIME_DOWN — "the engine is down" while the engine
# is merely still thinking — which is exactly the bug this replaced (a flat 20 s abandoned
# every UserCommand whose provider call needed more than 20 s of its 60 s budget).
DISPATCH_SLACK_S = 2.0
MIN_DISPATCH_S = 5.0
# v13.4 field fix (runtime.log 2026-12-24): the desktop host asks for 240 s on
# UserCommand/ConfirmResult (bridge.rs deadline_ms_for, pinned by its own
# tests), but this worker clamped every dispatch to 90 s and replied E_TIMEOUT
# at exactly 90.0s while the runtime was still honestly working — that is the
# line the user's log shows: "dispatch op=UserCommand … exceeded 90.0s —
# replying E_TIMEOUT", heard by the user as "internet search fails / network
# problem" because a slow live search lives inside UserCommand. The envelope's
# own deadline governs; this ceiling only has to stop a truly absurd value.
MAX_DISPATCH_S = 240.0


def _envelope_dispatch_timeout(request: bytes) -> float:
    """Worker wait for this request: envelope deadline_ms + slack, clamped to [5, 240] s.

    A missing or unparseable deadline falls back to the runtime's own default budget
    (DEFAULT_DEADLINE_MS), so worker and runtime never disagree about how long is long.
    """
    deadline_ms: Any = None
    try:
        env = json.loads(request)
        if isinstance(env, dict):
            deadline_ms = env.get("deadline_ms")
    except (ValueError, TypeError):
        deadline_ms = None
    if not isinstance(deadline_ms, (int, float)) or isinstance(deadline_ms, bool) or deadline_ms <= 0:
        deadline_ms = DEFAULT_DEADLINE_MS
    return max(MIN_DISPATCH_S, min(MAX_DISPATCH_S, deadline_ms / 1000.0 + DISPATCH_SLACK_S))


def _dispatch_on_worker(loop: asyncio.AbstractEventLoop, bridge: Bridge, request: bytes,
                        *, timeout: float | None = None,
                        dispatch: Any = None) -> bytes:
    """Run one dispatch from the pipe worker thread; on timeout, answer E_TIMEOUT — never silence."""
    wait_for = _envelope_dispatch_timeout(request) if timeout is None else timeout
    run = _dispatch_line if dispatch is None else dispatch
    future = asyncio.run_coroutine_threadsafe(run(request, bridge), loop)
    try:
        return future.result(timeout=wait_for)
    except FuturesTimeoutError:
        future.cancel()
        env_id, op = "0", None
        try:
            env = json.loads(request)
            if isinstance(env, dict):
                env_id, op = str(env.get("id", "0")), env.get("op")
        except (ValueError, TypeError):
            pass
        log.warning("dispatch op=%s id=%s exceeded %.1fs — replying E_TIMEOUT",
                    op, env_id, wait_for)
        reply = {"v": 7, "id": env_id, "ok": False, "result": None,
                 "error": {"code": "E_TIMEOUT",
                           "message": f"no reply within {wait_for:.0f}s",
                           "retryable": True}}
        return json.dumps(reply, ensure_ascii=False).encode() + b"\n"


def runtime_home() -> pathlib.Path:
    base = pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura"))
    base.mkdir(parents=True, exist_ok=True)
    return base


def socket_path() -> pathlib.Path:
    return runtime_home() / "runtime.sock"


def bridge_for_host(token: str | None = None) -> Bridge:
    """Build the runtime bridge with the exact session token supplied by the Tauri host.

    The packaged host is the token authority. Refuse to mint a second, unrelated token here:
    that would leave the shell running but make every authenticated IPC call fail.
    """
    value = token if token is not None else os.environ.get("AURA_SESSION_TOKEN")
    if not value or len(value) < 32 or len(value) > 512 or not value.isascii():
        raise RuntimeError("AURA_SESSION_TOKEN is missing or invalid")
    return Bridge(token=SessionToken(value))


async def _dispatch_line(line: bytes, bridge: Bridge) -> bytes:
    if len(line) > 1_000_000:
        reply = {"v": 7, "id": "0", "ok": False, "result": None,
                 "error": {"code": "E_PAYLOAD_TOO_LARGE", "retryable": False}}
    else:
        raw: Any = None
        try:
            raw = json.loads(line)
            reply = await bridge.call(raw)
        except Exception as exc:                           # never leak a traceback to the host
            env_id = str(raw.get("id", "0")) if isinstance(raw, dict) else "0"
            op = raw.get("op") if isinstance(raw, dict) else None
            if not hasattr(exc, "code"):
                log.exception("unhandled error in ipc op=%s id=%s", op, env_id)
            reply = error_reply(env_id, exc, op=op)
    return json.dumps(reply, ensure_ascii=False).encode() + b"\n"


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, bridge: Bridge) -> None:
    try:
        while True:
            line = await reader.readline()
            if not line:
                break
            writer.write(await _dispatch_line(line, bridge))
            await writer.drain()
            if len(line) > 1_000_000:
                break
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


async def serve(bridge: Bridge, path: pathlib.Path | None = None) -> asyncio.AbstractServer | _WindowsNamedPipeServer:
    if os.name == "nt":
        log.info("runtime listening on \\\\.\\pipe\\aura-runtime (current-user ACL)")
        return _WindowsNamedPipeServer(bridge)
    path = path or socket_path()
    if path.exists():
        path.unlink()                                       # stale socket from a crash
    server = await asyncio.start_unix_server(lambda r, w: _handle(r, w, bridge), path=str(path))
    os.chmod(path, 0o600)                                   # only this user
    log.info("runtime listening on %s", path)
    return server


class Client:
    """Host-side helper. The Rust host implements the same three lines."""

    def __init__(self, path: pathlib.Path | None = None, token: str = ""):
        self.path, self.token = path or socket_path(), token

    async def call(self, envelope: dict, timeout: float = 30.0) -> dict:
        # the token in the envelope wins: a test that sends a bad token must reach the runtime
        frame = {**envelope, "token": envelope.get("token") or self.token}
        r, w = await asyncio.open_unix_connection(str(self.path))
        try:
            w.write(json.dumps(frame, ensure_ascii=False).encode() + b"\n")
            await w.drain()
            line = await asyncio.wait_for(r.readline(), timeout=timeout)
            return json.loads(line)
        finally:
            w.close()


class _WindowsNamedPipeServer:
    """Single-client-at-a-time byte-mode named pipe, ACLed to its creating user and SYSTEM.

    Tauri serializes calls through one authenticated runtime client. The worker thread owns the
    blocking Win32 accept/read/write calls; each JSON line is dispatched back onto asyncio.
    """
    def __init__(self, bridge: Bridge):
        self.bridge = bridge
        self.loop = asyncio.get_running_loop()
        self.stopping = threading.Event()
        self.closed = asyncio.Event()
        self.worker = threading.Thread(
            target=self._run, name="aura-named-pipe", daemon=True
        )

    def _run(self) -> None:
        import time as _time
        consecutive_busy = 0
        last_log = 0.0
        try:
            while not self.stopping.is_set():
                try:
                    _windows_pipe_roundtrip(self.loop, self.bridge)
                    consecutive_busy = 0
                except Exception as exc:
                    if self.stopping.is_set():
                        break
                    # v9.8 — field log had 97,522 of these lines (4/s, for hours).
                    # Rate-limit to one line per 10 s; a normal client hiccup is
                    # not a log flood.
                    now = _time.monotonic()
                    if now - last_log > 10.0:
                        # v13.4 field fix: name the real failure (winerror/message),
                        # not just "(OSError)" — the user's log had 97k bare lines
                        # and no way to tell a disconnect from a busy pipe.
                        detail = getattr(exc, 'winerror', None) or getattr(exc, 'errno', None) or exc
                        log.warning("named-pipe request failed (%s: %s)", type(exc).__name__, str(detail)[:120])
                        last_log = now
                    if _is_pipe_busy(exc):
                        consecutive_busy += 1
                        if consecutive_busy >= 20:
                            # The pipe NAME is owned by another process (a zombie
                            # runtime from a double spawn). This process can never
                            # serve; storming the log forever was the old behaviour.
                            log.error(
                                "named pipe aura-runtime is owned by another process — "
                                "exiting cleanly instead of storming")
                            self.stopping.set()
                            os._exit(0)  # noqa: S603 — deliberate, this runtime cannot serve
                    else:
                        consecutive_busy = 0
                    self.stopping.wait(0.25)
        finally:
            self.loop.call_soon_threadsafe(self.closed.set)

    async def __aenter__(self):
        self.worker.start()
        return self

    async def __aexit__(self, *_exc):
        self.close()
        await self.wait_closed()

    async def serve_forever(self) -> None:
        await self.closed.wait()

    def close(self) -> None:
        self.stopping.set()
        if os.name == "nt":
            threading.Thread(target=self._wake_worker, name="aura-pipe-stop", daemon=True).start()

    def _wake_worker(self) -> None:
        deadline = time.monotonic() + 3
        while self.worker.is_alive() and time.monotonic() < deadline:
            if _wake_windows_pipe():
                return
            time.sleep(0.025)

    async def wait_closed(self) -> None:
        await self.closed.wait()


def _wake_windows_pipe() -> bool:
    """Connect once to release a worker blocked in ConnectNamedPipe during clean shutdown."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateFileW(r"\\.\pipe\aura-runtime", 0xC0000000, 0, None, 3, 0, None)
    if handle != ctypes.c_void_p(-1).value:
        kernel32.CloseHandle(handle)
        return True
    return False


def _is_pipe_busy(exc: Exception) -> bool:
    """True when the failure means 'another process owns the pipe name'
    (ERROR_ACCESS_DENIED=5 or ERROR_PIPE_BUSY=231), not a client hiccup."""
    winerror = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
    if winerror in (5, 231):
        return True
    text = str(exc).lower()
    return "already in use" in text or "access is denied" in text


def _windows_pipe_roundtrip(loop: asyncio.AbstractEventLoop, bridge: Bridge) -> None:
    """Accept exactly one bounded UTF-8 JSON line and return one line response."""
    if os.name != "nt":
        raise OSError("Windows named pipes are unavailable on this platform")
    import ctypes
    from ctypes import wintypes

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                    ("bInheritHandle", wintypes.BOOL)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    handle_type = wintypes.HANDLE
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    kernel32.CreateNamedPipeW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(SecurityAttributes),
    ]
    kernel32.CreateNamedPipeW.restype = handle_type
    kernel32.ConnectNamedPipe.argtypes = [handle_type, ctypes.c_void_p]
    kernel32.ConnectNamedPipe.restype = wintypes.BOOL
    kernel32.ReadFile.argtypes = [
        handle_type, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    kernel32.ReadFile.restype = wintypes.BOOL
    kernel32.WriteFile.argtypes = [
        handle_type, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    kernel32.WriteFile.restype = wintypes.BOOL
    kernel32.FlushFileBuffers.argtypes = [handle_type]
    kernel32.DisconnectNamedPipe.argtypes = [handle_type]
    kernel32.CloseHandle.argtypes = [handle_type]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    descriptor = ctypes.c_void_p()
    if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        "D:P(A;;GA;;;OW)(A;;GA;;;SY)", 1, ctypes.byref(descriptor), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    security = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
    pipe_name = r"\\.\pipe\aura-runtime"
    handle = kernel32.CreateNamedPipeW(pipe_name, 0x00000003, 0x00000000, 1,
                                       65_536, 65_536, 0, ctypes.byref(security))
    if handle == ctypes.c_void_p(-1).value:
        kernel32.LocalFree(descriptor)
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        connected = kernel32.ConnectNamedPipe(handle, None)
        if not connected and ctypes.get_last_error() != 535:  # ERROR_PIPE_CONNECTED
            raise ctypes.WinError(ctypes.get_last_error())
        data = bytearray()
        while b"\n" not in data:
            buffer = ctypes.create_string_buffer(4096)
            count = wintypes.DWORD()
            ok = kernel32.ReadFile(handle, buffer, len(buffer), ctypes.byref(count), None)
            if count.value:
                data.extend(buffer.raw[:count.value])
            if len(data) > 1_000_000:
                response = (b'{"v":7,"id":"0","ok":false,"result":null,'
                            b'"error":{"code":"E_PAYLOAD_TOO_LARGE","retryable":false}}\n')
                break
            if b"\n" in data:
                request = bytes(data).split(b"\n", 1)[0]
                # deadline-aligned wait: the runtime's own E_TIMEOUT (at the envelope
                # deadline) must be the reply the host sees — not a silent disconnect.
                response = _dispatch_on_worker(loop, bridge, request)
                break
            if not ok and ctypes.get_last_error() != 234:  # ERROR_MORE_DATA
                raise ctypes.WinError(ctypes.get_last_error())
        output = ctypes.create_string_buffer(response)
        offset = 0
        while offset < len(response):
            written = wintypes.DWORD()
            if not kernel32.WriteFile(handle, ctypes.byref(output, offset), len(response) - offset,
                                     ctypes.byref(written), None):
                raise ctypes.WinError(ctypes.get_last_error())
            if written.value == 0:
                raise OSError("named pipe accepted a zero-byte write")
            offset += written.value
        kernel32.FlushFileBuffers(handle)
    finally:
        kernel32.DisconnectNamedPipe(handle)
        kernel32.CloseHandle(handle)
        kernel32.LocalFree(descriptor)


if __name__ == "__main__":                                  # pragma: no cover - manual run
    from ..policy.policy import PolicyEngine
    from ..providers.router import Router, GeminiProvider
    from ..runtime import Runtime
    from ..storage.db import Store

    logging.basicConfig(level=logging.INFO)
    from ..session_log import start_session_log, stop_session_log
    start_session_log()  # v13.26.4: one log file for this run, AURA_HOME/logs
    from ..tools.window_manager import ensure_dpi_awareness
    ensure_dpi_awareness()   # v13.17: screenshot/UIA/SendInput share physical pixels
    eng = PolicyEngine()
    data_dir = runtime_home()
    rt = Runtime(router=Router([GeminiProvider()]), store=Store(data_dir / "aura.db"), engine=eng)
    br = rt.wire(bridge_for_host())
    if getattr(rt, "mcp", None) is not None:
        rt.mcp.restore()        # MCP Phase 1: reconnect opted-in servers (best-effort)

    async def main() -> None:
        srv = await serve(br)
        async with srv:
            await srv.serve_forever()

    try:
        asyncio.run(main())
    finally:
        stop_session_log()
