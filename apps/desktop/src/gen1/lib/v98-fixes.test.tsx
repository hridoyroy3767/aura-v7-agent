/**
 * v9.8 field-bug pins:
 *  1. saving provider settings must reach the RUNTIME, not just the webview's
 *     localStorage — the field build stored Endpoint / Model ID / Timeout and
 *     then never used any of them (only the API key ever travelled). The shim
 *     now pushes `save_provider_config` into AURA_HOME/provider_config.json.
 *  2. restartService is single-flight — the field log showed two runtimes
 *     started back-to-back (double spawn) fighting over the pipe name.
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { installGen1Bridge } from './shim';
import { saveSettings } from './store';

type Invoked = { cmd: string; args?: Record<string, unknown> };
let invoked: Invoked[] = [];

beforeAll(() => { installGen1Bridge(); });

beforeEach(() => {
  invoked = [];
  localStorage.clear();
  delete (globalThis as Record<string, unknown>).__TAURI__;
});

function withTauri(invoke: (cmd: string, args?: Record<string, unknown>) => Promise<unknown>) {
  (globalThis as Record<string, unknown>).__TAURI__ = { core: { invoke } };
}

describe('provider options reach the runtime (save_provider_config)', () => {
  it('saving settings pushes endpoint, model ID and timeout to the runtime', async () => {
    withTauri(async (cmd, args) => { invoked.push({ cmd, args }); return { ok: true }; });
    const ok = await saveSettings({
      providers: {
        nemotron: {
          endpoint: 'https://generativelanguage.googleapis.com/v1beta/openai',
          modelId: 'models/gemini-3.5-flash-lite',
          timeoutSeconds: 6,
          subModelId: 'sub-1',
        },
        geminiLive: { modelId: 'gemini-3.8-live', voice: 'Puck' },
      },
    });
    expect(ok).toBe(true);
    const call = invoked.find((c) => c.cmd === 'save_provider_config');
    expect(call).toBeTruthy();
    const cfg = (call!.args as { config: Record<string, unknown> }).config;
    expect(cfg.endpoint).toBe('https://generativelanguage.googleapis.com/v1beta/openai');
    expect(cfg.modelId).toBe('models/gemini-3.5-flash-lite');
    expect(cfg.timeoutSeconds).toBe(6);      // stored as typed; runtime clamps to 10..120
    expect(cfg.subModelId).toBe('sub-1');
    expect(cfg.liveModelId).toBe('gemini-3.8-live');
  });

  it('without a Tauri host the local settings still save (web preview)', async () => {
    const ok = await saveSettings({ providers: { nemotron: { modelId: 'x' } } });
    expect(ok).toBe(true);
    expect(invoked.length).toBe(0);
  });
});

describe('restartService is single-flight', () => {
  it('two overlapping restarts share ONE sidecar_restart invoke', async () => {
    let release: (v: unknown) => void = () => {};
    withTauri((cmd) => {
      invoked.push({ cmd });
      if (cmd === 'sidecar_restart') return new Promise((res) => { release = res; });
      return Promise.resolve({ ok: true });
    });
    const bridge = (window as unknown as {
      stonic?: { restartService: () => Promise<void> };
    }).stonic;
    expect(bridge).toBeTruthy();
    const a = bridge!.restartService();
    const b = bridge!.restartService();
    release({ ok: true });
    await Promise.all([a, b]);
    expect(invoked.filter((c) => c.cmd === 'sidecar_restart').length).toBe(1);
  });
});
