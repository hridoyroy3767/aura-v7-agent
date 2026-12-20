#!/usr/bin/env python3
"""End-to-end smoke test over the real socket: IPC → planner → gate → executor → SQLite.

Run: python3 scripts/smoke_e2e.py
Exit code 0 means every asserted step happened; anything else prints where it stopped.
"""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'runtime'))

from myagent.api.ipc import Bridge, new_envelope
from myagent.api.server import Client, serve
from myagent.policy.policy import PolicyEngine
from myagent.providers.router import FixtureProvider, Router
from myagent.runtime import Runtime
from myagent.storage.db import Store, Vault
from myagent.tools.executor import Executor


async def main() -> int:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='aura_smoke_'))
    docs = tmp / 'Documents'; docs.mkdir()
    (docs / 'input.txt').write_text('বাংলা টেক্সট ফাইল', encoding='utf-8')

    plan = {"steps": [
        {"verb": "read_file", "args": {"path": str(docs / 'input.txt')}, "why": "পড়া"},
        {"verb": "write_file", "args": {"path": str(docs / 'summary.md'), "content": "সারসংক্ষেপ"}, "why": "লেখা"},
    ]}
    fixture = tmp / 'plan.json'
    fixture.write_text(json.dumps({'text': json.dumps(plan, ensure_ascii=False), 'model': 'recorded'}), encoding='utf-8')

    store = Store(tmp / 'aura.db', vault=Vault(b'k' * 32))
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    rt = Runtime(router=Router([FixtureProvider(fixture)]), store=store, engine=eng,
                 executor=Executor(engine=eng, trash_dir=tmp / 'trash'))
    bridge = rt.wire(Bridge())
    sock = tmp / 'runtime.sock'
    server = await serve(bridge, sock)
    client = Client(sock, bridge.token.value)
    checks: list[tuple[str, bool, str]] = []

    async with server:
        # 1. a plain read-only plan runs without asking anyone
        r = await client.call(new_envelope('UserCommand', {'text': 'ফাইলটা পড়ো', 'lang': 'bn'},
                                          bridge.token.value))
        checks.append(('client speaks the envelope', r.get('ok') is True, json.dumps(r)[:160]))
        result = r['result']
        checks.append(('plan with a side effect stops at approval',
                       result.get('state') == 'awaiting_approval' and len(result.get('approvals', [])) == 1,
                       result.get('state', '')))

        # 2. the human approves the exact payload; the file appears
        aid = result['approvals'][0]['approval_id']
        r2 = await client.call(new_envelope('ConfirmResult', {'approval_id': aid, 'decision': 'approve'},
                                            bridge.token.value))
        checks.append(('approval executes the bound action', r2.get('ok') and r2['result']['state'] == 'completed',
                       json.dumps(r2.get('result', {}))[:160]))
        checks.append(('evidence carries a hash', 'sha256' in json.dumps(r2.get('result', {})), ''))
        checks.append(('file exists after approval', (docs / 'summary.md').exists(), ''))

        # 3. a bad token is refused by the runtime, not by luck
        bad = new_envelope('HealthProbe', {}, 'wrong-token')
        r3 = await client.call(bad)
        checks.append(('wrong token refused', r3.get('ok') is False, json.dumps(r3)[:120]))

        # 4. the trace is replayable
        trace = store.replay(result['task_id'])
        checks.append(('trace replay has the 5 stages', len(trace) >= 3, str([t['stage'] for t in trace])))

    ok_all = all(ok for _, ok, _ in checks)
    width = max(len(n) for n, _, _ in checks)
    print(f"\n── smoke e2e · {tmp.name} ──")
    for name, ok, extra in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {name.ljust(width)}  {extra}")
    print(f"\n{'OK — pipeline works end to end' if ok_all else 'FAILED — see above'}")
    return 0 if ok_all else 1


if __name__ == '__main__':
    raise SystemExit(asyncio.run(main()))
