/**
 * v13.26.16 — Settings → Agent limits, frontend half: the three numbers
 * mirror into the runtime agent_prefs (Bridge limiter + per-task replan
 * budget read them per call), clamped to the ranges the page promises.
 * The sub-agents value is stored for the future engine — the Settings
 * field itself is disabled with that stated plainly, never faked.
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { installGen1Bridge } from './shim';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

const pipeCalls: Array<{ op: string; payload: Record<string, unknown> }> = [];
const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    pipeCalls.push({ op, payload });
    return { v: 7, id: 'x', op, ok: true, result: { prefs: payload, ok: true } } as never;
  },
} as Transport;

function aura() {
  return (window as unknown as { aura: { api(m: string, p: string, b?: unknown): Promise<{ status: number; data: any }> } }).aura;
}

const tick = () => new Promise((r) => setTimeout(r, 40));

beforeAll(() => {
  setTransport(stub);
  installGen1Bridge();
});

beforeEach(() => {
  pipeCalls.length = 0;
  window.localStorage.clear();
});

describe('Agent limits mirror', () => {
  it('sends the three limits to the runtime on save', async () => {
    await aura().api('PUT', '/v1/settings', {
      limits: { maxConcurrentTasks: 5, maxConcurrentSubagents: 4, maxReplans: 3 },
    });
    await tick();
    const call = pipeCalls.find((c) => c.op === 'MemoryManage' && c.payload.action === 'agent_prefs');
    expect(call?.payload).toMatchObject({
      max_concurrent_tasks: 5,
      max_concurrent_subagents: 4,
      max_replans: 3,
    });
  });

  it('clamps out-of-range values to the ranges the page promises', async () => {
    await aura().api('PUT', '/v1/settings', {
      limits: { maxConcurrentTasks: 99, maxConcurrentSubagents: 0, maxReplans: -2 },
    });
    await tick();
    const call = pipeCalls.find((c) => c.op === 'MemoryManage' && c.payload.action === 'agent_prefs');
    expect(call?.payload).toMatchObject({
      max_concurrent_tasks: 8,
      max_concurrent_subagents: 1,
      max_replans: 0,
    });
  });
});
