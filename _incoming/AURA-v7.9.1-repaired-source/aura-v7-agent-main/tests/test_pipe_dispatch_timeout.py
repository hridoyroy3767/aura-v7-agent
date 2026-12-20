"""v7.1.2 — the pipe worker must answer E_TIMEOUT, never hang up in silence.

Regression: the Windows worker used a flat 20 s wait while UserCommand's envelope budget
is 60 s. A provider call needing more than 20 s was abandoned without a reply; the host
read the disconnect as a transport failure and showed "E_RUNTIME_DOWN — the engine is
down" while the engine was still thinking (and HealthProbe, being fast, kept the status
chip green). Worker wait now follows the envelope deadline, and the timeout reply is an
honest E_TIMEOUT.
"""
from __future__ import annotations

import asyncio
import json
import threading
import time

from myagent.api.server import (
    MAX_DISPATCH_S,
    MIN_DISPATCH_S,
    _dispatch_on_worker,
    _envelope_dispatch_timeout,
)


def test_worker_wait_follows_the_envelope_deadline():
    # UserCommand's budget: 60 s + slack — the runtime's own E_TIMEOUT must win the race
    assert _envelope_dispatch_timeout(b'{"deadline_ms": 60000}') == 62.0
    # a missing/unparseable deadline falls back to the runtime's default budget + slack
    assert _envelope_dispatch_timeout(b'{"op": "HealthProbe"}') == 17.0
    assert _envelope_dispatch_timeout(b"not json at all") == 17.0
    assert _envelope_dispatch_timeout(b'{"deadline_ms": true}') == 17.0  # bool is not a budget
    # clamps: a tiny deadline still gets a floor, an absurd one a cap
    assert _envelope_dispatch_timeout(b'{"deadline_ms": 1000}') == MIN_DISPATCH_S
    assert _envelope_dispatch_timeout(b'{"deadline_ms": 100000000}') == MAX_DISPATCH_S


def _loop_thread() -> asyncio.AbstractEventLoop:
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, name="test-loop", daemon=True).start()
    return loop


def test_a_dispatch_that_never_answers_gets_a_proper_timeout_reply():
    loop = _loop_thread()
    try:
        async def slow(_line, _bridge):
            await asyncio.sleep(30)
            return b'{"v":7}\n'

        req = json.dumps({"v": 7, "id": "env-9", "op": "UserCommand",
                          "deadline_ms": 60000}).encode()
        out = _dispatch_on_worker(loop, None, req, timeout=0.25, dispatch=slow)
        reply = json.loads(out)
        assert reply["ok"] is False
        assert reply["id"] == "env-9"          # correlation id is echoed, not invented
        assert reply["error"]["code"] == "E_TIMEOUT"
        assert reply["error"]["retryable"] is True
        assert out.endswith(b"\n")             # still one JSON line on the wire
    finally:
        time.sleep(0.05)                       # let the cancelled sleep unwind first
        loop.call_soon_threadsafe(loop.stop)


def test_a_fast_dispatch_returns_its_real_reply_untouched():
    loop = _loop_thread()
    try:
        async def fast(_line, _bridge):
            return b'{"v":7,"id":"x","ok":true,"result":1,"error":null}\n'

        out = _dispatch_on_worker(loop, None, b'{"id":"x","deadline_ms":15000}',
                                  timeout=2.0, dispatch=fast)
        assert json.loads(out)["ok"] is True
    finally:
        time.sleep(0.05)
        loop.call_soon_threadsafe(loop.stop)
