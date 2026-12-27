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
      aura?: { restartService: () => Promise<void> };
    }).aura;
    expect(bridge).toBeTruthy();
    const a = bridge!.restartService();
    const b = bridge!.restartService();
    release({ ok: true });
    await Promise.all([a, b]);
    expect(invoked.filter((c) => c.cmd === 'sidecar_restart').length).toBe(1);
  });
});


/* ── v9.9 — the E_TIMEOUT hint names the real fix, and the settings page shows
   the timeout that is ACTUALLY in effect (floor 60) instead of a lie. */
import { errorHint } from '../../lib/ipc';
import { render, screen } from '@testing-library/react';
import { SettingsPage } from '../pages/settings';
import { store as gen1store } from './store';

describe('v9.9 — honest timeout', () => {
  it('E_TIMEOUT hint says how long AURA really waits and that local commands work offline', () => {
    // v13.10: the old pin expected the advice "Set Settings → Providers → Timeout (s)
    // to 60 or more" — that advice became WRONG when v13.4 made the runtime wait the
    // request's own deadline (240 s for chat): the setting is no longer the fix, so
    // the hint now states the real wait instead. Pin the truth, not the old wording.
    const hint = errorHint('E_TIMEOUT') ?? '';
    expect(hint).toContain('4 minutes');
    expect(hint).toContain('brightness');
    expect(hint).toContain('without any network');
  });

  it('typing 6 in Timeout shows the effective 60, never a silent lie', async () => {
    gen1store.set({
      settings: {
        providers: {
          nemotron: { endpoint: '', modelId: '', timeoutSeconds: 6, subModelId: '' },
          geminiLive: { modelId: '', voice: 'Puck' },
          tavily: { searchDepth: 'basic', maxResults: 5, includeDomains: [] },
        },
      },
    });
    render(<SettingsPage />);
    // navigate to the Providers section (default) — the effective line is visible
    const lines = await screen.findAllByText(/In effect: 60 seconds/);
    expect(lines.length).toBeGreaterThan(0);
    gen1store.set({ settings: null });
  });
});
