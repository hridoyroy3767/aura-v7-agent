/**
 * v13.26.15 — Settings → PC control made real, frontend half.
 * Pins: toggles mirror to the runtime pc_prefs (the executor gate), the
 * emergency shortcut registers through the Rust host and reports honestly,
 * pc.action events reach the overlay window, and the overlay renders its
 * outline / pill / marker layers from those events.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';

// --- Tauri module mocks (overlay component + shim window access) ---
const overlayHandlers = new Map<string, (e: { payload: unknown }) => void>();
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
    isMaximized: async () => false,
    onResized: async () => () => undefined,
    onMoved: async () => () => undefined,
    onFocusChanged: async () => () => undefined,
    minimize: async () => undefined,
    maximize: async () => undefined,
    unmaximize: async () => undefined,
    close: async () => undefined,
    startDragging: async () => undefined,
    setFullscreen: async () => undefined,
  }),
}));

import { installGen1Bridge } from './shim';
import { emit } from '../../bridge/events';
import { pcActionPayload, setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';
import { PcOverlay } from '../../bridge/PcOverlay';

const pipeCalls: Array<{ op: string; payload: Record<string, unknown> }> = [];
const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    pipeCalls.push({ op, payload });
    return { v: 7, id: 'x', op, ok: true, result: { prefs: payload, ok: true } } as never;
  },
} as Transport;

// --- __TAURI__ global stub (the shim's guarded host access) ---
const hostCalls: Array<{ name: string; args: Record<string, unknown> }> = [];
const hostEmits: Array<{ event: string; payload: unknown }> = [];
const hostListeners = new Map<string, (e: unknown) => void>();
let emergencyResult: unknown = 'Ctrl+Alt+Shift+S';

function installHostStub(): void {
  (globalThis as unknown as { __TAURI__: unknown }).__TAURI__ = {
    core: {
      invoke: vi.fn(async (name: string, args: Record<string, unknown>) => {
        hostCalls.push({ name, args });
        if (name === 'configure_emergency_shortcut') return emergencyResult;
        return true;
      }),
    },
    event: {
      emit: vi.fn((event: string, payload: unknown) => { hostEmits.push({ event, payload }); }),
      listen: vi.fn((event: string, cb: (e: unknown) => void) => { hostListeners.set(event, cb); }),
    },
  };
}

function aura() {
  return (window as unknown as { aura: Record<string, (...a: never[]) => unknown> }).aura as {
    api(method: string, path: string, body?: unknown): Promise<{ status: number; data: any }>;
    onShortcut(cb: (s: { accelerator: string | null; requested: string }) => void): () => void;
    onEmergencyStop(cb: () => void): () => void;
  };
}

const tick = () => new Promise((r) => setTimeout(r, 40));

beforeAll(() => {
  setTransport(stub);
  installHostStub();
  installGen1Bridge();
});

beforeEach(() => {
  pipeCalls.length = 0;
  hostCalls.length = 0;
  hostEmits.length = 0;
  window.localStorage.clear();
});

describe('pc.action payload', () => {
  it('labels verbs plainly and carries measured click points', () => {
    expect(pcActionPayload('screen_click', { x: 412, y: 96, label: 'the OK button' }))
      .toEqual({ verb: 'screen_click', label: 'Clicking: the OK button', x: 412, y: 96 });
    expect(pcActionPayload('open_app', { launched: true }))
      .toEqual({ verb: 'open_app', label: 'Opening', x: null, y: null });
    expect(pcActionPayload('calculate', 'junk'))
      .toEqual({ verb: 'calculate', label: 'calculate', x: null, y: null });
  });
});

describe('Settings → PC control wiring', () => {
  it('mirrors the toggles into the runtime pc prefs on save', async () => {
    await aura().api('PUT', '/v1/settings', {
      computerUse: { enabled: false, screenObservation: false, monitorIndex: 2 },
    });
    await tick();
    const call = pipeCalls.find((c) => c.op === 'MemoryManage' && c.payload.action === 'pc_prefs');
    expect(call?.payload).toMatchObject({ enabled: false, screen_observation: false, monitor_index: 2 });
  });

  it('registers the emergency shortcut and reports the canonical accelerator', async () => {
    const seen: Array<{ accelerator: string | null; requested: string }> = [];
    aura().onShortcut((s) => seen.push(s));
    await aura().api('PUT', '/v1/settings', {
      computerUse: { emergencyStopShortcut: 'Ctrl+Alt+Shift+S' },
    });
    await tick();
    expect(hostCalls.some((c) => c.name === 'configure_emergency_shortcut')).toBe(true);
    expect(seen.some((s) => s.accelerator === 'Ctrl+Alt+Shift+S' && s.requested === 'Ctrl+Alt+Shift+S')).toBe(true);
  });

  it('reports honestly when the host cannot register the shortcut', async () => {
    emergencyResult = null; // host refused (in use / bad accelerator)
    const seen: Array<{ accelerator: string | null; requested: string }> = [];
    aura().onShortcut((s) => seen.push(s));
    await aura().api('PUT', '/v1/settings', {
      computerUse: { emergencyStopShortcut: 'Ctrl+Alt+Q' },
    });
    await tick();
    emergencyResult = 'Ctrl+Alt+Shift+S';
    expect(seen.some((s) => s.accelerator === null && s.requested === 'Ctrl+Alt+Q')).toBe(true);
  });

  it('settings saves never create the overlay; pc.action creates it lazily', async () => {
    await aura().api('PUT', '/v1/settings', {
      computerUse: { enabled: true, overlaysEnabled: true, monitorIndex: 1 },
    });
    await tick();
    // v13.26.25 — a settings save alone must NOT conjure the fullscreen
    // overlay window (it did, and blacked out the monitor); creation is
    // owned by the pc.action path.
    expect(hostCalls.some((c) => c.name === 'pc_overlay_show')).toBe(false);
    emit('events', { type: 'pc.action', payload: { verb: 'screen_click', label: 'Clicking', x: 5, y: 6 } });
    await tick();
    await tick();
    expect(hostCalls.some((c) => c.name === 'pc_overlay_show' && c.args.monitorIndex === 1)).toBe(true);
    await aura().api('PUT', '/v1/settings', { computerUse: { enabled: false } });
    await tick();
    expect(hostCalls.some((c) => c.name === 'pc_overlay_hide')).toBe(true);
  });

  it('forwards pc.action events to the overlay window', async () => {
    emit('events', { type: 'pc.action', payload: { verb: 'screen_click', label: 'Clicking', x: 5, y: 6 } });
    await tick();
    expect(hostEmits.some((e) => e.event === 'aura-pc-action')).toBe(true);
  });

  it('emergency stop fires the emergency channel (toast + voice stop path)', async () => {
    const handler = hostListeners.get('aura-emergency-stop');
    expect(handler).toBeTypeOf('function');
    let fired = 0;
    aura().onEmergencyStop(() => { fired++; });
    await act(async () => { handler!({}); });
    expect(fired).toBe(1);
  });
});

describe('PcOverlay rendering', () => {
  it('renders a dim (inactive) outline by default, then pill + click marker from an action', async () => {
    const { container } = render(<PcOverlay />);
    await vi.waitFor(() => expect(overlayHandlers.get('aura-pc-action')).toBeTypeOf('function'));
    // v13.26.26: no permanent border — the outline exists but is dimmed
    // (opacity 0) until an action turns it on.
    expect(container.querySelector('.pcov-outline')).not.toBeNull();
    expect(container.querySelector('.pcov-outline--on')).toBeNull();

    await act(async () => {
      overlayHandlers.get('aura-pc-config')!({ payload: { outline: false, pill: true, marker: true } });
    });
    await act(async () => {
      overlayHandlers.get('aura-pc-action')!({ payload: { verb: 'screen_click', label: 'Clicking: OK', x: 120, y: 40 } });
    });
    expect(screen.getByText('Clicking: OK')).toBeTruthy();
    expect(container.querySelector('.pcov-marker')).not.toBeNull();
    expect(container.querySelector('.pcov-outline')).toBeNull(); // layer toggled off live
  });

  it('v13.26.26: outline lights up only while an action runs', async () => {
    const { container } = render(<PcOverlay />);
    await vi.waitFor(() => expect(overlayHandlers.get('aura-pc-action')).toBeTypeOf('function'));
    expect(container.querySelector('.pcov-outline--on')).toBeNull(); // quiet = invisible
    await act(async () => {
      overlayHandlers.get('aura-pc-action')!({ payload: { verb: 'screen_click', label: 'Clicking', x: 10, y: 10 } });
    });
    expect(container.querySelector('.pcov-outline--on')).not.toBeNull(); // acting = visible
  });
});
