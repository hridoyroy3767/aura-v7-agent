/**
 * v9.6 field-bug pins (installed-app defect hunt):
 *  1. Window control buttons must never sit inside a data-tauri-drag-region —
 *     a press inside a drag region starts a window drag instead of clicking
 *     (the user's min/max/close stayed dead on WebView2).
 *  2. win() takes three independent paths and a SILENT dead end is forbidden:
 *     raw `plugin:window|*` over the proven ipc invoke pipe, and a visible toast
 *     when every path fails (the old code logged and returned null).
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { App } from '../App';
import { installGen1Bridge, } from './shim';
import { store } from './store';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

const hoisted = vi.hoisted(() => ({ getCurrentWindow: vi.fn() }));
vi.mock('@tauri-apps/api/window', () => ({ getCurrentWindow: hoisted.getCurrentWindow }));

const stub: Transport = {
  kind: 'tauri',
  async call(op: string) {
    if (op === 'UserCommand') {
      return { v: 7, id: 'u', op, ok: true, result: { task_id: 't', state: 'completed', evidence: { verb: 'answer', ok: true, data: { message: 'ঠিক আছে' }, ms: 1, verified: true } } } as never;
    }
    return { v: 7, id: 'x', op, ok: true, result: { alive: true, checks: {}, mode: 'test', ok: true, configured: false, data: {} } } as never;
  },
};

beforeAll(() => { setTransport(stub); installGen1Bridge(); });

beforeEach(() => {
  store.set({ route: 'home', routeArg: null, messages: [], conversationId: null, sending: false, tab: 'CHATS', toast: null });
  delete (globalThis as Record<string, unknown>).__TAURI__;
  hoisted.getCurrentWindow.mockReset();
});

describe('window buttons are never inside a drag region', () => {
  it('no ancestor of Minimize/Maximize/Close carries data-tauri-drag-region', async () => {
    render(<App />);
    for (const label of ['Minimize', 'Maximize', 'Close']) {
      const button = screen.getByLabelText(label);
      let node: HTMLElement | null = button.parentElement;
      while (node) {
        expect(node.hasAttribute('data-tauri-drag-region')).toBe(false);
        node = node.parentElement;
      }
    }
    // the bar itself stays draggable — regions live on the siblings instead
    expect(document.querySelector('.titlebar [data-tauri-drag-region]')).toBeTruthy();
  });
});

describe('win() never ends in a silent dead end', () => {
  it('falls back to raw plugin:window|* over the ipc invoke pipe', async () => {
    hoisted.getCurrentWindow.mockImplementation(() => { throw new Error('no module window'); });
    const invoked: Array<[string, unknown]> = [];
    (globalThis as Record<string, unknown>).__TAURI__ = {
      core: {
        invoke: async (cmd: string, args?: unknown) => {
          invoked.push([cmd, args]);
          if (cmd === 'window_control' || cmd === 'begin_window_drag') {
            throw new Error(`Command ${cmd} not found`);
          }
          return null;
        },
      },
    };
    await installWin();
    expect(await winRef!('minimize')).toBe(true);
    // the app-level command is tried first, then the plugin fallback lands
    expect(invoked[0]?.[0]).toBe('window_control');
    expect(invoked.some(([c]) => c === 'plugin:window|minimize')).toBe(true);
  });

  it('uses the bundled static import when the global module is absent', async () => {
    const minimize = vi.fn(async () => undefined);
    hoisted.getCurrentWindow.mockReturnValue({
      minimize, toggleMaximize: vi.fn(async () => undefined),
      isMaximized: vi.fn(async () => true), close: vi.fn(async () => undefined),
    });
    await installWin();
    expect(await winRef!('minimize')).toBe(true);
    expect(minimize).toHaveBeenCalled();
  });

  it('shows a visible Bangla toast when every path fails', async () => {
    hoisted.getCurrentWindow.mockImplementation(() => { throw new Error('no module window'); });
    await installWin();
    expect(await winRef!('close')).toBe(null);
    const state = store.get() as { toast?: { text: string; err: boolean } | null };
    expect(state.toast?.err).toBe(true);
    expect(state.toast?.text).toContain('উইন্ডো কন্ট্রোল ব্যর্থ');
  });
});

/* the win() helper is internal to the shim — expose it through the bridge */
let winRef: ((a: 'minimize' | 'maximize' | 'close') => Promise<boolean | null>) | null = null;
async function installWin(): Promise<void> {
  installGen1Bridge();
  const b = (window as unknown as { stonic?: { win?: typeof winRef } }).stonic;
  winRef = b?.win ?? null;
  expect(winRef).toBeTruthy();
}
