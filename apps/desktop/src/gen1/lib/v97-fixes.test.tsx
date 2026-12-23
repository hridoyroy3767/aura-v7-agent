/**
 * v9.7 field-bug pins:
 *  1. window buttons drive the app-level `window_control`/`begin_window_drag`
 *     commands FIRST — the field build denied every plugin:window|* call (the
 *     Tauri capabilities file was missing entirely).
 *  2. every chat turn sends lang 'bn'/'en' (the contract enum). The old literal
 *     'auto' made the runtime reject EVERY message with E_SCHEMA_INVALID — the
 *     field bug "chat box never answers".
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { App } from '../App';
import { installGen1Bridge } from './shim';
import { store } from './store';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

const hoisted = vi.hoisted(() => ({ getCurrentWindow: vi.fn() }));
vi.mock('@tauri-apps/api/window', () => ({ getCurrentWindow: hoisted.getCurrentWindow }));

const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];
const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'UserCommand') {
      return { v: 7, id: 'u', op, ok: true, result: { task_id: 't', state: 'completed', evidence: { verb: 'answer', ok: true, data: { message: 'ঠিক আছে' }, ms: 1, verified: true } } } as never;
    }
    return { v: 7, id: 'x', op, ok: true, result: { alive: true, checks: {}, mode: 'test', ok: true, configured: false, data: {} } } as never;
  },
};

beforeAll(() => { setTransport(stub); installGen1Bridge(); });

beforeEach(() => {
  calls.length = 0;
  store.set({ route: 'home', routeArg: null, messages: [], conversationId: null, sending: false, tab: 'CHATS', toast: null });
  delete (globalThis as Record<string, unknown>).__TAURI__;
  hoisted.getCurrentWindow.mockReset();
});

describe('window buttons prefer the app-level commands', () => {
  it('minimize goes through window_control with the action name', async () => {
    const invoked: Array<[string, unknown]> = [];
    (globalThis as Record<string, unknown>).__TAURI__ = {
      core: { invoke: async (cmd: string, args?: unknown) => { invoked.push([cmd, args]); return true; } },
    };
    installGen1Bridge();
    const win = (window as unknown as { stonic?: { win?: (a: string) => Promise<boolean | null> } }).stonic?.win;
    expect(await win!('minimize')).toBe(true);
    expect(invoked[0]?.[0]).toBe('window_control');
    expect(invoked[0]?.[1]).toEqual({ action: 'minimize' });
  });

  it('drag goes through begin_window_drag', async () => {
    const invoked: Array<[string, unknown]> = [];
    (globalThis as Record<string, unknown>).__TAURI__ = {
      core: { invoke: async (cmd: string, args?: unknown) => { invoked.push([cmd, args]); return true; } },
    };
    installGen1Bridge();
    const win = (window as unknown as { stonic?: { win?: (a: string) => Promise<boolean | null> } }).stonic?.win;
    expect(await win!('drag')).toBe(true);
    expect(invoked[0]?.[0]).toBe('begin_window_drag');
  });
});

describe('chat sends contract-valid language (bn/en, never auto)', () => {
  it('Bangla text goes out as lang=bn', async () => {
    render(<App />);
    const input = screen.getByPlaceholderText('Type instruction...');
    fireEvent.change(input, { target: { value: 'কেমন আছো' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(calls.some((c) => c.op === 'UserCommand')).toBe(true));
    const last = calls.filter((c) => c.op === 'UserCommand').pop();
    expect(last?.payload.lang).toBe('bn');
    expect(last?.payload.text).toBe('কেমন আছো');
  });

  it('English text goes out as lang=en', async () => {
    render(<App />);
    const input = screen.getByPlaceholderText('Type instruction...');
    fireEvent.change(input, { target: { value: 'hello there' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(calls.some((c) => c.op === 'UserCommand')).toBe(true));
    const last = calls.filter((c) => c.op === 'UserCommand').pop();
    expect(last?.payload.lang).toBe('en');
  });
});
