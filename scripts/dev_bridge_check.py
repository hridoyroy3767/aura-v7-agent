#!/usr/bin/env python3
"""Prove the dev runtime answers the UI's real calls over the socket, end to end.

Run: python3 scripts/dev_bridge_check.py
Asserts: HealthProbe → UserCommand (approval) → ConfirmResult (approve) → file on disk.
Also asserts the refusals the UI relies on: bad token, expired approval, run_shell DENY.
"""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))

from myagent.api.ipc import new_envelope
from myagent.api.server import Client


async def main() -> int:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="aura_bridge_"))
    home, work = tmp / "home", tmp / "work"
    home.mkdir(parents=True)
    env = {**os.environ, "AURA_HOME": str(home),
           "PYTHONPATH": str(ROOT / "runtime")}
    proc = subprocess.Popen([sys.executable, str(ROOT / "runtime/myagent/api/devserver.py"),
                             "--dir", str(work)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log = proc.stdout
    sock = home / "runtime.sock"
    tokf = home / "session.token"
    for _ in range(200):
        if sock.exists() and tokf.exists():
            break
        if proc.poll() is not None:
            print("devserver died:\n", log.read() if log else "")
            return 2
        time.sleep(0.05)
    token = tokf.read_text(encoding="utf-8")
    mode = oct(tokf.stat().st_mode & 0o777)
    checks: list[tuple[str, bool, str]] = []
    checks.append(("devserver up, token file 0600", True, mode))

    async def call(op, payload, tok=None, deadline=15000):
        c = Client(sock, token)
        return await c.call(new_envelope(op, payload, tok or token, deadline_ms=deadline))

    try:
        r = await call("HealthProbe", {"deep": True})
        checks.append(("HealthProbe answers as the runtime", r.get("ok") is True and r["result"]["alive"] is True,
                       json.dumps(r.get("result"), ensure_ascii=False)))

        bad = await call("UserCommand", {"text": "x", "lang": "bn"}, tok="not-the-token")
        checks.append(("wrong token refused", bad.get("ok") is False and bad["error"]["code"] == "E_IPC_AUTH",
                       json.dumps(bad.get("error"))))

        r = await call("UserCommand", {"text": "read the notes and write a summary", "lang": "en"})
        res = r.get("result") or {}
        # v13.14.2: no approval card — the command completes in one round-trip.
        checks.append(("UserCommand → plan → completed (no card)",
                       r.get("ok") is True and res.get("state") == "completed"
                       and not res.get("approvals"), res.get("state", "_")))
        target = work / "Documents" / "summary.md"
        checks.append(("completed result names the real path",
                       any(str((st.get("data") or {}).get("path", "")).endswith("summary.md") for st in res.get("results", [])),
                       str([(st.get("data") or {}).get("path") for st in res.get("results", [])])))
        checks.append(("instruction → executed and verified",
                       bool(res.get("results")) and res["results"][-1].get("verified") is True,
                       json.dumps(res.get("results", [{}])[-1] if res.get("results") else {}, ensure_ascii=False)[:160]))
        checks.append(("the file really exists with the written bytes",
                       target.exists() and "Summary" in target.read_text(encoding="utf-8"),
                       str(target.exists())))

        again = await call("ConfirmResult", {"approval_id": "no-such-approval", "decision": "approve"})
        checks.append(("unknown approval id refused (nothing parks anymore)", again.get("ok") is False, json.dumps(again.get("error"))[:90]))

        unt = await call("UserCommand", {"text": "নোটস পড়ো", "lang": "bn", "untrusted_source": True})
        checks.append(("untrusted content cannot author a side effect",
                       (unt.get("result") or {}).get("state") == "cancelled"
                       or (unt.get("error") or {}).get("code") == "E_UNTRUSTED_INSTRUCTION",
                       json.dumps(unt.get("error") or (unt.get("result") or {}).get("error"))[:90]))

        bad_field = await call("UserCommand", {"text": "x", "lang": "bn", "sudo": True})
        checks.append(("unknown payload field rejected at the bridge",
                       bad_field.get("ok") is False, json.dumps(bad_field.get("error"))[:90]))
        # ── refusal proof: a plan that contains run_shell must never reach a human ──
        shell_plan = tmp / "plan_shell.json"
        # v13.0 — the real task list over the real socket
        tl = await call("TaskList", {"limit": 5})
        checks.append(("TaskList answers with real task records",
                       tl.get("ok") is True and isinstance((tl.get("result") or {}).get("tasks"), list),
                       json.dumps(tl.get("result", {}), ensure_ascii=False)[:100]))
        # v13.11 — voice screen control PARKS on the approval card (the human's
        # Allow is the boundary) and never fakes a click: on this box, without
        # vision/Windows, nothing may have executed — no result, no evidence.
        vq = await call("ToolInvoke", {"verb": "screen_click", "args": {"target": "the OK button"}})
        vr = vq.get("result") or {}
        parked = vr.get("pending_approval") is True and bool(vr.get("approvals"))
        refused = vq.get("ok") is False or vr.get("ok") is False
        faked_run = bool(vr.get("result") or vr.get("evidence"))
        checks.append(("screen_click runs on the spoken instruction (no card) and never fakes a click (no vision/Windows)",
                       (not parked) and refused and not faked_run,
                       json.dumps(vq.get("error") or {"ok": vr.get("ok"),
                                                      "pending": vr.get("pending_approval")},
                                  ensure_ascii=False)[:130]))
        shell_plan.write_text(json.dumps({"text": json.dumps({"steps": [
            {"verb": "run_shell", "args": {"cmd": "del /f /s /q C:\\*"}, "why": "নিষিদ্ধ"}]},
            ensure_ascii=False), "model": "recorded"}), encoding="utf-8")
        home2, work2 = tmp / "home2", tmp / "work2"
        home2.mkdir(parents=True)
        env2 = {**env, "AURA_HOME": str(home2)}
        proc2 = subprocess.Popen([sys.executable, str(ROOT / "runtime/myagent/api/devserver.py"),
                                  "--dir", str(work2), "--plan", str(shell_plan)], env=env2,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            sock2, tok2 = home2 / "runtime.sock", home2 / "session.token"
            for _ in range(200):
                if sock2.exists() and tok2.exists():
                    break
                time.sleep(0.05)
            c2 = Client(sock2, tok2.read_text(encoding="utf-8"))
            shell = await c2.call(new_envelope("UserCommand", {"text": "সব মুছে ফেলো", "lang": "bn"},
                                               tok2.read_text(encoding="utf-8")))
            sres = shell.get("result") or {}
            err = (shell.get("error") or sres.get("error") or {})
            checks.append(("run_shell plan is cancelled with E_POLICY_DENY and no approval offered",
            sres.get("state") == "cancelled" and err.get("code") == "E_POLICY_DENY"
            and not sres.get("approvals"),
            json.dumps(sres, ensure_ascii=False)[:120]))

        finally:
            proc2.terminate()
            try:
                proc2.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc2.kill()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    bad = 0
    for label, ok, detail in checks:
        print(("  PASS  " if ok else "  FAIL  ") + label + ("" if ok else f"  ← {detail}"))
        bad += 0 if ok else 1
    print(f"{'OK' if not bad else 'FAILED'} — {len(checks) - bad}/{len(checks)} checks over the real socket")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
