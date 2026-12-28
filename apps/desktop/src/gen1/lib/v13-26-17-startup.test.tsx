/**
 * v13.26.17 — Settings → Startup, frontend half.
 * Pins: "Launch at Windows login" mirrors into the Rust host (Run key) and
 * the toggle REVERTS when Windows refuses (never claims what didn't
 * happen); "Start the AI automatically on launch" fires the normal agent
 * start once at boot (through the voice-enabled gate), and only then.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { installGen1Bridge } from './shim';
import { setTransport } from '../../bridge/backend';
import { subscribe } from '../../bridge/events';
import type { Transport } from '../../lib/ipc';

const pipeCalls: Array<{ op: string; payload: Record<string, unknown> }> = [];
const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    pipeCalls.push({ op, payload });
    return { v: 7, id: 'x', op, ok: true, result: { ok: true } } as never;
  },
} as Transport;

// __TAURI__ host stub: the Run-key command reports a controllable reality.
const hostCalls: Array<{ name: string; args: Record<string, unknown> }> = [];
let launchActual: unknown = false;
function installHostStub(): void {
  (globalThis as unknown as { __TAURI__: unknown }).__TAURI__ = {
    core: {
      invoke: vi.fn(async (name: string, args: Record<string, unknown>) => {
        hostCalls.push({ name, args });
        if (name === 'set_launch_at_login') return launchActual;
        return true;
      }),
    },
    event: { emit: vi.fn(() => undefined), listen: vi.fn(() => undefined) },
  };
}

function aura() {
  return (window as unknown as { aura: { api(m: string, p: string, b?: unknown): Promise<{ status: number; data: any }> } }).aura;
}

const tick = () => new Promise((r) => setTimeout(r, 40));

beforeAll(() => {
  // Seed BEFORE install: auto-start on launch is ON for this boot.
  window.localStorage.setItem('aura.gen1.v1', JSON.stringify({
    settings: {
      startup: { launchAtLogin: false, startAgentOnLaunch: true },
      voice: { enabled: true },
    },
  }));
  setTransport(stub);
  installHostStub();
  installGen1Bridge();
});

beforeEach(() => {
  // NOTE: no localStorage.clear() here — the boot seed must survive until
  // the auto-start test (first) has seen the 900 ms boot timer fire.
  pipeCalls.length = 0;
  hostCalls.length = 0;
});

describe('Startup page wiring', () => {
  // FIRST: the boot-time auto-start (its 900 ms timer reads the seed above).
  it('starts the agent once at boot when Start-on-launch is on', async () => {
    const seen: string[] = [];
    const unsub = subscribe('voice:cmd', (frame) => {
      try { seen.push(String((JSON.parse(frame.data) as { action?: string }).action ?? '')); } catch { /* noop */ }
    });
    try {
      await vi.waitFor(() => expect(seen).toContain('start'), { timeout: 4000 });
    } finally {
      unsub();
    }
  });

  it('applies Launch at login through the host and keeps the toggle when Windows agrees', async () => {
    window.localStorage.clear();
    launchActual = true;
    await aura().api('PUT', '/v1/settings', { startup: { launchAtLogin: true } });
    await tick();
    expect(hostCalls.some((c) => c.name === 'set_launch_at_login' && c.args.enabled === true)).toBe(true);
    const got = await aura().api('GET', '/v1/settings');
    expect(got.data.settings.startup.launchAtLogin).toBe(true);
    launchActual = false;
  });

  it('reverts the toggle when the host refuses (Windows said no)', async () => {
    window.localStorage.clear();
    launchActual = false; // reg.exe failed → actual stays off
    await aura().api('PUT', '/v1/settings', { startup: { launchAtLogin: true } });
    await tick();
    const got = await aura().api('GET', '/v1/settings');
    expect(got.data.settings.startup.launchAtLogin).toBe(false);
  });
});
