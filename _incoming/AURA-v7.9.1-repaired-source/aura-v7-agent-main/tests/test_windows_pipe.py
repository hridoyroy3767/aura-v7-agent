"""P1 Windows-only smoke test for the real JSON-line named-pipe transport."""
import asyncio
import ctypes
import json
import os
import pathlib
import sys
import time
from ctypes import wintypes

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))
from myagent.api.ipc import Bridge, SessionToken, new_envelope
from myagent.api.server import serve


@pytest.mark.skipif(os.name != "nt", reason="Win32 named pipe is only available on Windows")
def test_current_user_named_pipe_round_trip_and_authentication():
    token = "c" * 64
    bridge = Bridge(token=SessionToken(token))

    @bridge.op("HealthProbe")
    def health(payload):
        return {"healthy": True, "deep": payload["deep"]}

    def pipe_exchange(envelope):
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
        kernel32.WaitNamedPipeW.restype = wintypes.BOOL
        kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.WriteFile.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
        ]
        kernel32.WriteFile.restype = wintypes.BOOL
        kernel32.ReadFile.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
        ]
        kernel32.ReadFile.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        name = r"\\.\pipe\aura-runtime"
        deadline = time.monotonic() + 5
        handle = ctypes.c_void_p(-1).value
        while time.monotonic() < deadline:
            kernel32.WaitNamedPipeW(name, 100)
            handle = kernel32.CreateFileW(name, 0xC0000000, 0, None, 3, 0, None)
            if handle != ctypes.c_void_p(-1).value:
                break
            time.sleep(0.025)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())

        try:
            frame = json.dumps(envelope, ensure_ascii=False).encode("utf-8") + b"\n"
            output = ctypes.create_string_buffer(frame)
            written = wintypes.DWORD()
            if not kernel32.WriteFile(handle, output, len(frame), ctypes.byref(written), None):
                raise ctypes.WinError(ctypes.get_last_error())
            response = bytearray()
            while b"\n" not in response:
                buffer = ctypes.create_string_buffer(4096)
                count = wintypes.DWORD()
                if not kernel32.ReadFile(handle, buffer, len(buffer), ctypes.byref(count), None):
                    raise ctypes.WinError(ctypes.get_last_error())
                response.extend(buffer.raw[:count.value])
            return json.loads(bytes(response).split(b"\n", 1)[0])
        finally:
            kernel32.CloseHandle(handle)

    async def scenario():
        server = await serve(bridge)
        async with server:
            running = asyncio.create_task(server.serve_forever())
            good = new_envelope("HealthProbe", {"deep": True}, token)
            good_reply = await asyncio.wait_for(asyncio.to_thread(pipe_exchange, good), timeout=10)
            bad = new_envelope("HealthProbe", {"deep": False}, "d" * 64)
            bad_reply = await asyncio.wait_for(asyncio.to_thread(pipe_exchange, bad), timeout=10)
            server.close()
            await asyncio.wait_for(running, timeout=3)
            return good_reply, bad_reply

    good_reply, bad_reply = asyncio.run(scenario())
    assert good_reply["ok"] is True
    assert good_reply["result"] == {"healthy": True, "deep": True}
    assert bad_reply["ok"] is False
    assert bad_reply["error"]["code"] == "E_IPC_AUTH"
