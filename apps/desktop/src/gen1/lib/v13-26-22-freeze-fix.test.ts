/**
 * v13.26.22 — the field freeze (app stuck STARTING, dead window buttons,
 * "(Not Responding)" overlay) must never recur:
 *  - BOOT never creates the overlay window (the sync creation deadlocked
 *    the host main thread; creation is lazy now — first PC action or a
 *    Settings toggle, via the async Rust command);
 *  - pc.action shows the overlay BEFORE the action event fires;
 *  - agent start/stop waits are bounded: a wedged host/pipe surfaces an
 *    honest ERROR/STOPPED, never an eternal STARTING/STOPPING.
 * Runtime behavior of the boot sequence is pinned at the source level in
 * tests/test_v13_26_22_freeze_fix.py.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { installGen1Bridge, __agentState } from './shim';
import { emit } from '../../bridge/events';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

const seq: string[] = [];
let hangPipe = false;

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    if (hangPipe) return new Promise<never>(() => undefined);
    return { v: 7, id: 'x', op, ok: true, result: { prefs: payload, ok: true, state: 'ready', configured: true } } as never;
  },
} as Transport;

function installHostStub(): void {
  (globalThis as unknown as { __TAURI__: unknown }).__TAURI__ = {
    core: {
      invoke: vi.fn(async (name: string) => {
        seq.push(`invoke:${name}`);
        return true;
      }),
    },
    event: {
      emit: vi.fn(async (event: string) => { seq.push(`emit:${event}`); }),
      listen: vi.fn(async () => () => undefined),
    },
  };
}

function aura() {
  return (window as unknown as { aura: any }).aura;
}
const tick = () => new Promise((r) => setTimeout(r, 40));

beforeAll(() => {
  installHostStub();
  setTransport(stub);
  installGen1Bridge();
});

beforeEach(() => {
  seq.length = 0;
  hangPipe = false;
});

describe('v13.26.22 freeze fix', () => {
  it('boot does not create the overlay window', async () => {
    await tick();
    expect(seq).not.toContain('invoke:pc_overlay_show');
  });

  it('first pc.action lazily shows the overlay, then emits the action', async () => {
    emit('events', { type: 'pc.action', payload: { verb: 'screen_click', label: 'Clicking', x: 5, y: 6 } });
    await tick();
    await tick();
    const showAt = seq.indexOf('invoke:pc_overlay_show');
    const emitAt = seq.indexOf('emit:aura-pc-action');
    expect(showAt).toBeGreaterThanOrEqual(0);
    expect(emitAt).toBeGreaterThan(showAt);
  });

  it('agent start times out into ERROR instead of eternal STARTING', async () => {
    window.localStorage.setItem('settings', JSON.stringify({ voice: { enabled: true } }));
    hangPipe = true;
    vi.useFakeTimers();
    try {
      const p = aura().api('POST', '/v1/agent/start', {});
      await vi.advanceTimersByTimeAsync(30001);
      const r = await p;
      expect(r.data.state).toBe('ERROR');
      expect(__agentState()).toBe('ERROR');
    } finally {
      vi.useRealTimers();
      hangPipe = false;
    }
  });

  it('agent stop times out into STOPPED instead of eternal STOPPING', async () => {
    hangPipe = true;
    vi.useFakeTimers();
    try {
      const p = aura().api('POST', '/v1/agent/stop', {});
      await vi.advanceTimersByTimeAsync(15001);
      const r = await p;
      expect(r.data.state).toBe('STOPPED');
      expect(__agentState()).toBe('STOPPED');
    } finally {
      vi.useRealTimers();
      hangPipe = false;
    }
  });
});
