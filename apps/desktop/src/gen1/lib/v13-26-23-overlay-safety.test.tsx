/**
 * v13.26.23 — the black-screen fix, frontend half:
 *  - the overlay webview acks readiness (pc_overlay_ready invoke) on mount
 *    and on every config receipt — the host window stays hidden until a
 *    live webview proves itself, so it can never cover the monitor black;
 *  - the emergency stop hides the overlay window (one-keystroke escape).
 * Runtime/host pins live in tests/test_v13_26_23_overlay_safety.py.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render } from '@testing-library/react';

const readyCalls = vi.hoisted(() => [] as string[]);
const overlayHandlers = vi.hoisted(() => new Map<string, (e: { payload: unknown }) => void>());
vi.mock('@tauri-apps/api/core', () => ({
  invoke: vi.fn(async (n: string) => { readyCalls.push(n); return undefined; }),
}));
vi.mock('@tauri-apps/api/event', () => ({
  listen: vi.fn(async (event: string, cb: (e: { payload: unknown }) => void) => {
    overlayHandlers.set(event, cb);
    return () => { overlayHandlers.delete(event); };
  }),
  emit: vi.fn(async () => undefined),
}));
vi.mock('@tauri-apps/api/window', () => ({
  getCurrentWindow: () => ({
    outerPosition: async () => ({ x: 0, y: 0 }),
    scaleFactor: async () => 1,
  }),
}));

import { installGen1Bridge } from './shim';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';
import { PcOverlay } from '../../bridge/PcOverlay';

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    return { v: 7, id: 'x', op, ok: true, result: { prefs: payload, ok: true, state: 'ready' } } as never;
  },
} as Transport;

const seq: string[] = [];
const hostListeners = new Map<string, (e: unknown) => void>();
function installHostStub(): void {
  (globalThis as unknown as { __TAURI__: unknown }).__TAURI__ = {
    core: {
      invoke: vi.fn(async (name: string) => { seq.push(`invoke:${name}`); return true; }),
    },
    event: {
      emit: vi.fn(async (event: string) => { seq.push(`emit:${event}`); }),
      listen: vi.fn(async (event: string, cb: (e: unknown) => void) => {
        hostListeners.set(event, cb);
        return () => { hostListeners.delete(event); };
      }),
    },
  };
}

const tick = () => new Promise((r) => setTimeout(r, 40));

beforeAll(() => {
  installHostStub();
  setTransport(stub);
  installGen1Bridge();
});

beforeEach(() => {
  seq.length = 0;
  readyCalls.length = 0;
  overlayHandlers.clear();
});

describe('v13.26.23 overlay safety', () => {
  it('overlay webview acks readiness on mount', async () => {
    render(<PcOverlay />);
    await act(async () => { await tick(); });
    expect(readyCalls).toContain('pc_overlay_ready');
  });

  it('a config receipt re-acks readiness (settings re-enable path)', async () => {
    render(<PcOverlay />);
    await act(async () => { await tick(); });
    const before = readyCalls.filter((n) => n === 'pc_overlay_ready').length;
    const handler = overlayHandlers.get('aura-pc-config');
    expect(handler).toBeTypeOf('function');
    await act(async () => { handler!({ payload: { outline: true } }); await tick(); });
    const after = readyCalls.filter((n) => n === 'pc_overlay_ready').length;
    expect(after).toBeGreaterThan(before);
  });

  it('emergency stop hides the overlay window', async () => {
    const handler = hostListeners.get('aura-emergency-stop');
    expect(handler).toBeTypeOf('function');
    await act(async () => { handler!({}); await tick(); });
    expect(seq).toContain('invoke:pc_overlay_hide');
  });
});
