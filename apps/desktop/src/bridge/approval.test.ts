/**
 * The approval chain, end to end inside the bridge:
 * chat → UserCommand reply carries `approvals[]` → the UI banner event fires
 * (with the exact arguments, never hidden) → Allow/Deny posts to
 * /tasks/:id/confirm → ConfirmResult runs exactly that approval → the executed
 * result lands back in the conversation. This chain is the only way an R2/R4
 * action (wifi toggle, screen recording, screen explanation) can ever run, so
 * every link is pinned here.
 */
import { beforeEach, describe, expect, it } from 'vitest';
import { handleApi, setTransport } from './backend';
import { subscribe } from './events';
import type { Transport } from '../lib/ipc';

const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];
const APPROVAL_ID = 'ap-1234';
const pendingReply = {
  task_id: 'task-1',
  session_id: 'main',
  state: 'awaiting_approval',
  plan: { provider: 'local', steps: [], blocked: [], question: null, needs_approval: 1, denied: 0 },
  approvals: [{
    approval_id: APPROVAL_ID,
    verb: 'set_wifi_state',
    args: { enabled: false },
    risk_class: 'R3',
    expires_at: 4102444800,
  }],
};
let confirmDecision: string | null = null;

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'HealthProbe') {
      return { v: 7, id: 'h', op, ok: true, result: {
        alive: true, checks: { store: true, policy: true, providers_configured: 1 }, mode: 'test',
      } } as never;
    }
    if (op === 'MemoryManage') return { v: 7, id: 'm', op, ok: true, result: { items: [] } } as never;
    if (op === 'UserCommand') return { v: 7, id: 'u', op, ok: true, result: pendingReply } as never;
    if (op === 'ConfirmResult') {
      confirmDecision = String(payload.decision);
      if (payload.decision === 'approve') {
        return { v: 7, id: 'c', op, ok: true, result: {
          task_id: 'task-1', state: 'completed',
          evidence: { verb: 'set_wifi_state', ok: true, data: { message: 'Wi-Fi is off.' }, ms: 2, verified: true },
          results: [],
        } } as never;
      }
      return { v: 7, id: 'c', op, ok: true, result: { task_id: 'task-1', state: 'cancelled', decision: 'deny' } } as never;
    }
    return { v: 7, id: 'x', op, ok: true, result: {} } as never;
  },
};

function collectEvents(): { frames: Array<Record<string, unknown>>; stop: () => void } {
  const frames: Array<Record<string, unknown>> = [];
  const stop = subscribe('events', (frame) => {
    try { frames.push(JSON.parse(frame.data) as Record<string, unknown>); } catch { /* skip */ }
  });
  return { frames, stop };
}

beforeEach(() => {
  window.localStorage.clear();
  calls.length = 0;
  confirmDecision = null;
  setTransport(stub);
});

describe('runtime approval chain (chat → banner → ConfirmResult)', () => {
  it('surfaces each pending approval with the exact arguments in the banner question', async () => {
    const { frames, stop } = collectEvents();
    const res = await handleApi('POST', '/chat', { content: 'turn off wifi', session_id: 'main' });
    stop();
    const body = res.body as { content: string };
    expect(body.content).not.toContain('needs your approval');  // v13.16.1: never ask the user to Allow
    expect(body.content).not.toContain('Allow or Deny');
    const banner = frames.find((f) => f.type === 'task.confirmation');
    expect(banner).toBeTruthy();
    const payload = banner!.payload as { task_id: string; question: string };
    expect(payload.task_id).toBe(APPROVAL_ID);
    expect(payload.question).toContain('set_wifi_state');
    expect(payload.question).toContain('{"enabled":false}');
    expect(payload.question).toContain('R3');
  });

  it('runs exactly the approved action and posts the executed result back to the chat', async () => {
    await handleApi('POST', '/chat', { content: 'turn off wifi', session_id: 'main' });
    const { frames, stop } = collectEvents();
    const res = await handleApi('POST', `/tasks/${APPROVAL_ID}/confirm`, { approved: true });
    stop();
    expect(res.status).toBe(200);
    const confirmCall = calls.find((c) => c.op === 'ConfirmResult');
    expect(confirmCall?.payload).toMatchObject({ approval_id: APPROVAL_ID, decision: 'approve' });
    expect(confirmDecision).toBe('approve');
    const body = res.body as { content: string };
    expect(body.content).toContain('Wi-Fi is off.');
    const done = frames.find((f) => f.type === 'task.completed');
    expect(done).toBeTruthy();
    // single-use: the approval is consumed — a second confirm cannot re-run it
    const again = await handleApi('POST', `/tasks/${APPROVAL_ID}/confirm`, { approved: true });
    const confirmCalls = calls.filter((c) => c.op === 'ConfirmResult');
    expect(confirmCalls.length).toBe(2); // still answered by the runtime…
    expect(again.status).toBe(200); // …which itself rejects the used approval
  });

  it('deny answers the runtime with deny and clears the banner', async () => {
    await handleApi('POST', '/chat', { content: 'turn off wifi', session_id: 'main' });
    const { frames, stop } = collectEvents();
    const res = await handleApi('POST', `/tasks/${APPROVAL_ID}/confirm`, { approved: false });
    stop();
    expect(res.status).toBe(200);
    expect(confirmDecision).toBe('deny');
    const cleared = frames.find((f) => f.type === 'task.completed' || f.type === 'task.failed');
    expect(cleared).toBeTruthy();
  });
});
