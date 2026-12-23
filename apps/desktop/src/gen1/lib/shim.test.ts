/**
 * Gen-1 shim contract tests — the /v1 surface routes onto the AURA bridge:
 * chat reaches UserCommand (with the real memory contract), agent start
 * drives the AURA voice engine path, settings persist deep-merged, and the
 * honest empty states stay honest (headlines need Tavily, no fake data).
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { installGen1Bridge } from './shim';
import { setTransport } from '../../bridge/backend';
import { validate, type Transport } from '../../lib/ipc';

const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];
const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'UserCommand') {
      return { v: 7, id: 'u', op, ok: true, result: { task_id: 't', state: 'completed', evidence: { verb: 'answer', ok: true, data: { message: 'hi back' }, ms: 1, verified: true } } } as never;
    }
    if (op === 'MemoryManage') {
      return { v: 7, id: 'm', op, ok: true, result: { items: [{ id: 'm-1', text: 'x', confidence: 0.9 }] } } as never;
    }
    return { v: 7, id: 'x', op, ok: true, result: { ok: true, configured: false, data: {} } } as never;
  },
};

function bridge() {
  return (window as unknown as { stonic: NonNullable<unknown> }).stonic as {
    api(method: string, path: string, body?: unknown): Promise<{ status: number; data: any }>;
  };
}

beforeAll(() => {
  setTransport(stub);
  installGen1Bridge();
});

beforeEach(() => {
  calls.length = 0;
  window.localStorage.clear();
});

describe('Gen-1 shim', () => {
  it('routes /v1/chat into the AURA chat turn and answers', async () => {
    const r = await bridge().api('POST', '/v1/chat', { text: 'hello there' });
    expect(r.status).toBe(200);
    expect(r.data.content).toContain('hi back');
    const turn = calls.find((c) => c.op === 'UserCommand');
    expect(turn?.payload.text).toBe('hello there');
    // memory contract: never the flag alone
    expect(validate('UserCommand', turn?.payload ?? {})).toBeNull();
  });

  it('starts and stops the AURA voice engine through /v1/agent', async () => {
    const start = await bridge().api('POST', '/v1/agent/start', {});
    expect(start.status).toBe(200);
    expect(start.data.can_stop !== undefined).toBe(true);
    // the shim synced the Gen-1 voice toggle into the AURA consent gate
    expect(calls.some((c) => c.op === 'HealthProbe')).toBe(true);
    await bridge().api('POST', '/v1/agent/stop', {});
    const state = await bridge().api('GET', '/v1/agent/state');
    expect(state.data.state).toBe('STOPPED');
  });

  it('serves the full settings schema and persists deep patches', async () => {
    const get1 = await bridge().api('GET', '/v1/settings');
    expect(get1.data.settings.providers.nemotron).toBeTruthy();
    expect(get1.data.settings.providers.geminiLive.modelId).toBe('gemini-3.8-live');
    expect(get1.data.settings.ui.autoConnectOnSend).toBe(true);
    await bridge().api('PUT', '/v1/settings', { ui: { autoConnectOnSend: false }, providers: { geminiLive: { voice: 'Charon' } } });
    const get2 = await bridge().api('GET', '/v1/settings');
    expect(get2.data.settings.ui.autoConnectOnSend).toBe(false);
    expect(get2.data.settings.providers.geminiLive.voice).toBe('Charon');
    // untouched branches survive the merge
    expect(get2.data.settings.providers.geminiLive.modelId).toBe('gemini-3.8-live');
  });

  it('keeps honest empty states: headlines need an OpenRouter key, tools come from the AURA registry', async () => {
    const h = await bridge().api('GET', '/v1/headlines');
    expect(h.data.configured).toBe(false);
    const tools = await bridge().api('GET', '/v1/tools');
    expect(Array.isArray(tools.data.tools)).toBe(true);
    expect(tools.data.tools.length).toBeGreaterThan(10);
    expect(typeof tools.data.tools[0]?.id).toBe('string');
  });

  it('stores notes and tasks locally with working list/detail', async () => {
    await bridge().api('POST', '/v1/notes', { body: 'test note' });
    const notes = await bridge().api('GET', '/v1/notes');
    expect(notes.data.notes).toHaveLength(1);
    await bridge().api('POST', '/v1/tasks', { goal: 'demo goal' });
    const tasks = await bridge().api('GET', '/v1/tasks');
    expect(tasks.data.tasks[0].goal).toBe('demo goal');
    const detail = await bridge().api('GET', `/v1/tasks/${tasks.data.tasks[0].id}`);
    expect(detail.data.goal).toBe('demo goal');
    await bridge().api('POST', `/v1/tasks/${tasks.data.tasks[0].id}/pause`, {});
    const paused = await bridge().api('GET', `/v1/tasks/${tasks.data.tasks[0].id}`);
    expect(paused.data.status).toBe('PAUSED');
  });

  it('404s unknown routes with a readable error', async () => {
    const r = await bridge().api('GET', '/v1/nope');
    expect(r.status).toBe(404);
    expect(r.data.error.message).toContain('No route');
  });
});
