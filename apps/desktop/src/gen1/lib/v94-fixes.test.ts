/**
 * v9.4 regression pins — the three bugs the user hit on the installed EXE:
 *  1. service 'ready' was emitted BEFORE React subscribed and lost forever,
 *     so `service.state` stayed 'starting' and the START AI button was
 *     disabled for good ("START হচ্ছে না").
 *  2. window buttons silently did nothing when the dynamic import failed.
 *  3. chat/provider failures surfaced as a useless raw code or dead end.
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { installGen1Bridge } from './shim';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

const okStub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    if (op === 'UserCommand') {
      return { v: 7, id: 'u', op, ok: true, result: { task_id: 't', state: 'completed', evidence: { verb: 'answer', ok: true, data: { message: 'hi back' }, ms: 1, verified: true } } } as never;
    }
    return { v: 7, id: 'x', op, ok: true, result: { ok: true, configured: true, data: {} } } as never;
  },
};

type Bridge = {
  api(method: string, path: string, body?: unknown): Promise<{ status: number; data: any }>;
  onService(cb: (s: { state: string; detail: string | null }) => void): () => void;
  win(a: 'minimize' | 'maximize' | 'close'): Promise<boolean | null>;
  restartService(): Promise<void>;
};
const bridge = () => (window as unknown as { stonic?: Bridge }).stonic;

beforeAll(() => { setTransport(okStub); installGen1Bridge(); });
beforeEach(() => { window.localStorage.clear(); setTransport(okStub); });

describe('service state survives the install-before-subscribe race', () => {
  it('a subscriber attached AFTER installGen1Bridge still gets ready', () => {
    // install already ran in beforeAll — before any subscriber existed.
    const got: Array<{ state: string }> = [];
    bridge()!.onService((s) => got.push(s));
    expect(got.map((s) => s.state)).toEqual(['ready']);
  });

  it('service state is ready, so the START AI button is not disabled', async () => {
    const state = await bridge()!.api('GET', '/v1/agent/state');
    // the button's `down` gate is `service.state !== 'ready'`; the event
    // pipeline must therefore deliver ready to the store subscription.
    const got: Array<{ state: string }> = [];
    bridge()!.onService((s) => got.push(s));
    expect(got[0]?.state).toBe('ready');
    expect(state.status).toBe(200);
  });
});

describe('window buttons use the Tauri global, never a silent dead end', () => {
  it('win("minimize") drives the current window through __TAURI__', async () => {
    const calls: string[] = [];
    (globalThis as any).__TAURI__ = {
      window: { getCurrentWindow: () => ({ minimize: async () => { calls.push('min'); }, toggleMaximize: async () => { calls.push('max'); }, isMaximized: async () => false, close: async () => { calls.push('close'); } }) },
    };
    expect(await bridge()!.win('minimize')).toBe(true);
    expect(calls).toEqual(['min']);
    expect(await bridge()!.win('close')).toBe(true);
    expect(calls).toEqual(['min', 'close']);
    delete (globalThis as any).__TAURI__;
  });
});

describe('failures speak Bangla and point at the fix', () => {
  it('chat transport failure returns a Bangla engine hint, not a raw code', async () => {
    setTransport({ kind: 'tauri', async call() { throw new Error('E_RUNTIME_DOWN: pipe'); } } as Transport);
    const r = await bridge()!.api('POST', '/v1/chat', { text: 'hi' });
    expect(r.status).toBeGreaterThanOrEqual(300);
    expect(String(r.data.error.message)).toContain('ইঞ্জিন');
  });

  it('provider test mints a real token instead of the old "next step" stub', async () => {
    // v10.0 — the test now asks the provider for its model list FIRST (the
    // STONIC behaviour the user demanded) and then still mints the real token;
    // both must happen and the old "next step" stub must stay dead.
    const seen: string[] = [];
    (globalThis as any).__TAURI__ = {
      core: { invoke: async (cmd: string) => {
        seen.push(cmd);
        if (cmd === 'provider_connection_test') return { ok: true, latency_ms: 5, detail: "Model 'gemini-3.8-live' is available.", error: null, live_models: ['gemini-3.8-live'], models_error: null };
        if (cmd === 'create_gemini_live_token') return { token: 'tok-1234567890abcdef', model: 'gemini-3.8-live', websocket_url: 'wss://example.invalid/ws', setup: {} };
        return true;
      } },
    };
    window.localStorage.setItem('aura.gen1.v1', JSON.stringify({ secrets: { geminiLive: { set: true, masked: '••••key' } } }));
    const r = await bridge()!.api('POST', '/v1/providers/geminiLive/test', {});
    expect(seen).toContain('provider_connection_test');   // models listed first
    expect(seen).toContain('create_gemini_live_token');   // real token still minted
    expect(r.data.live_models).toEqual(['gemini-3.8-live']);
    expect(String(r.data.error ?? '')).not.toContain('next step');
    delete (globalThis as any).__TAURI__;
  });

  it('a failing token mint explains the key problem in Bangla', async () => {
    (globalThis as any).__TAURI__ = {
      core: { invoke: async () => { throw new Error('E_CONFIG_MISSING'); } },
    };
    window.localStorage.setItem('aura.gen1.v1', JSON.stringify({ secrets: { geminiLive: { set: true, masked: '••••key' } } }));
    const r = await bridge()!.api('POST', '/v1/providers/geminiLive/test', {});
    expect(r.data.ok).toBe(false);
    expect(String(r.data.error)).toContain('Gemini API key');
    delete (globalThis as any).__TAURI__;
  });
});
