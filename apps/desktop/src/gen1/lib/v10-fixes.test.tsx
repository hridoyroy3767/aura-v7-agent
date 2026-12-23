/**
 * v10.0 field-bug pins — the user re-sent four screenshots (their AURA settings
 * vs the STONIC reference app) and demanded:
 *  1. "stonic er moto amr ta configer korbe" — the Providers page must carry the
 *     STONIC card headings and hint texts (the v9.8 "no headings" change was
 *     based on a mislabelled screenshot and is reverted).
 *  2. "stonic a jemon API key dear por test korle model gulo cole ase amr tay o
 *     asbe 3 tay e" — saving a key + Test connection must LIST the key's models
 *     in all three providers (Gemini, Groq, OpenRouter) as clickable chips.
 *  3. "akhon ami cacci 3 ta api use korte Gemini, Groq, and open router" — Groq
 *     and OpenRouter get their own cards with prefilled endpoints.
 *  4. "baki je je kaj ba configer korte hobe eta tumi neje kore nebe" — an old
 *     profile's EMPTY provider fields are filled with the user's own working
 *     STONIC configuration (Google's OpenAI-compatible endpoint +
 *     models/gemini-3.5-flash-lite), never overwriting what is already set.
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { installGen1Bridge } from './shim';
import { SettingsPage } from '../pages/settings';
import { store as gen1store } from './store';

type Invoked = { cmd: string; args?: Record<string, unknown> };
let invoked: Invoked[] = [];

beforeAll(() => { installGen1Bridge(); });

beforeEach(() => {
  invoked = [];
  localStorage.clear();
  delete (globalThis as Record<string, unknown>).__TAURI__;
  gen1store.set({ settings: null, secrets: {} });
});

function withTauri(invoke: (cmd: string, args?: Record<string, unknown>) => Promise<unknown>) {
  (globalThis as Record<string, unknown>).__TAURI__ = { core: { invoke } };
}

const api = (m: string, p: string, b?: unknown) =>
  (window as unknown as { stonic: { api: (m: string, p: string, b?: unknown) => Promise<{ status: number; data: any }> } }).stonic.api(m, p, b);

describe('v10.0 — STONIC-faithful Providers page', () => {
  it('renders the STONIC headings and hint texts, Groq + OpenRouter cards included', async () => {
    const r = await api('GET', '/v1/settings');
    gen1store.set({ settings: r.data.settings, secrets: {} });
    render(<SettingsPage />);
    expect(screen.getByText('Nemotron — reasoning brain')).toBeTruthy();
    expect(screen.getByText('Groq — fast reasoning')).toBeTruthy();
    expect(screen.getByText('OpenRouter — free & many models')).toBeTruthy();
    expect(screen.getByText('Gemini Live — voice')).toBeTruthy();
    expect(screen.getByText('Tavily — internet research')).toBeTruthy();
    // STONIC verbatim hints (their screenshots, word for word)
    expect(screen.getByText(/Default: models\/gemini-3\.8-live\. Click Test connection/)).toBeTruthy();
    expect(screen.getByText(/Default: Kore \(warm; good for Bangla\)/)).toBeTruthy();
    // prefilled endpoints — pasting a key is enough
    const inputs = screen.getAllByDisplayValue('https://api.groq.com/openai/v1');
    expect(inputs.length).toBeGreaterThan(0);
    expect(screen.getAllByDisplayValue('https://openrouter.ai/api/v1').length).toBeGreaterThan(0);
    expect(screen.getAllByDisplayValue('https://generativelanguage.googleapis.com/v1beta/openai').length).toBeGreaterThan(0);
  });
});

describe('v10.0 — Test connection lists the key\'s models (STONIC parity)', () => {
  it('groq: OK · ms · Model available + clickable model chips', async () => {
    withTauri(async (cmd, args) => {
      invoked.push({ cmd, args });
      if (cmd === 'save_provider_config') return { ok: true };
      if (cmd === 'provider_connection_test') {
        expect(args).toMatchObject({ provider: 'groq', endpoint: 'https://api.groq.com/openai/v1' });
        return { ok: true, latency_ms: 42, detail: "Model 'llama-3.3-70b-versatile' is available.", error: null, live_models: ['llama-3.3-70b-versatile', 'mixtral-8x7b'], models_error: null };
      }
      return { ok: true };
    });
    const r = await api('GET', '/v1/settings');
    gen1store.set({ settings: r.data.settings, secrets: {} });
    render(<SettingsPage />);
    const buttons = screen.getAllByRole('button', { name: 'Test connection' });
    expect(buttons.length).toBeGreaterThan(1);
    fireEvent.click(buttons[1] as HTMLElement); // card order: nemotron, groq, openrouter, geminiLive, tavily
    expect(await screen.findByText(/OK · 42 ms · Model 'llama-3\.3-70b-versatile' is available\./)).toBeTruthy();
    expect(screen.getByText(/Models your key can use — click to select:/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'mixtral-8x7b' })).toBeTruthy();
  });

  it('openrouter: failed auth still explains honestly', async () => {
    withTauri(async (cmd) => {
      invoked.push({ cmd });
      if (cmd === 'save_provider_config') return { ok: true };
      return { ok: false, latency_ms: 12, detail: null, error: 'The provider rejected the API key (HTTP 401). Check the key and try again.', live_models: null, models_error: null };
    });
    const r = await api('POST', '/v1/providers/openrouter/test');
    expect(r.data.ok).toBe(false);
    expect(String(r.data.error)).toContain('rejected the API key');
  });

  it('geminiLive: a model mismatch returns the list so a chip can fix it', async () => {
    withTauri(async (cmd, args) => {
      invoked.push({ cmd, args });
      if (cmd === 'provider_connection_test') {
        expect(args).toMatchObject({ provider: 'geminiLive' });
        return { ok: false, latency_ms: 300, detail: null, error: "'bogus-model' is not a Live model available to your key. Choose one below.", live_models: ['gemini-3.8-live', 'gemini-3.5-flash-live'], models_error: null };
      }
      return { ok: true };
    });
    const r = await api('POST', '/v1/providers/geminiLive/test');
    expect(r.data.ok).toBe(false);
    expect(r.data.live_models).toEqual(['gemini-3.8-live', 'gemini-3.5-flash-live']);
    // no live-session attempt when the model itself is wrong
    expect(invoked.filter((c) => c.cmd === 'create_gemini_live_token').length).toBe(0);
  });

  it('geminiLive: list OK + session test failing keeps the model list and says so', async () => {
    withTauri(async (cmd) => {
      invoked.push({ cmd });
      if (cmd === 'provider_connection_test') {
        return { ok: true, latency_ms: 300, detail: "Model 'gemini-3.8-live' is available.", error: null, live_models: ['gemini-3.8-live'], models_error: null };
      }
      if (cmd === 'create_gemini_live_token') return { token: 't'.repeat(24), websocket_url: 'wss://example.invalid/ws', setup: {} };
      return { ok: true };
    });
    const r = await api('POST', '/v1/providers/geminiLive/test');
    // jsdom has no WebSocket — the honest failure path: list preserved, error named
    expect(r.data.ok).toBe(false);
    expect(String(r.data.error)).toContain('Live session could not be opened');
    expect(r.data.live_models).toEqual(['gemini-3.8-live']);
  });
});

describe('v10.0 — keys for Groq / OpenRouter / Tavily reach the OS keyring', () => {
  it('saving a groq key calls save_provider_api_key + sidecar_restart', async () => {
    withTauri(async (cmd, args) => { invoked.push({ cmd, args }); return { ok: true }; });
    const r = await api('PUT', '/v1/secrets/groq', { value: 'gsk_test_key_0123456789abcdef' });
    expect(r.status).toBe(200);
    expect(r.data.masked).toContain('cdef');
    const save = invoked.find((c) => c.cmd === 'save_provider_api_key');
    expect(save?.args).toMatchObject({ provider: 'groq', apiKey: 'gsk_test_key_0123456789abcdef' });
    expect(invoked.filter((c) => c.cmd === 'sidecar_restart').length).toBe(1);
  });

  it('deleting an openrouter key removes it from the keyring too', async () => {
    withTauri(async (cmd, args) => { invoked.push({ cmd, args }); return { ok: true }; });
    const r = await api('DELETE', '/v1/secrets/openrouter');
    expect(r.status).toBe(200);
    const rm = invoked.find((c) => c.cmd === 'remove_provider_api_key');
    expect(rm?.args).toMatchObject({ provider: 'openrouter' });
  });
});

describe('v10.0 — empty provider fields fill with the user\'s STONIC config', () => {
  it('an old profile lands configured, existing values are never replaced', async () => {
    localStorage.setItem('aura.gen1.v1', JSON.stringify({
      settings: { providers: { nemotron: { endpoint: '', modelId: '', timeoutSeconds: 90, subModelId: 'keep-me' } } },
    }));
    const r = await api('GET', '/v1/settings');
    const nemo = r.data.settings.providers.nemotron;
    expect(nemo.endpoint).toBe('https://generativelanguage.googleapis.com/v1beta/openai');
    expect(nemo.modelId).toBe('models/gemini-3.5-flash-lite');
    expect(nemo.subModelId).toBe('keep-me');            // set values untouched
    expect(nemo.timeoutSeconds).toBe(90);               // set values untouched
    expect(r.data.settings.providers.groq.endpoint).toBe('https://api.groq.com/openai/v1');
    expect(r.data.settings.providers.openrouter.endpoint).toBe('https://openrouter.ai/api/v1');
  });

  it('the Voice default is Kore and Tavily max results is 5 (STONIC values)', async () => {
    const r = await api('GET', '/v1/settings');
    expect(r.data.settings.providers.geminiLive.voice).toBe('Kore');
    expect(r.data.settings.providers.tavily.maxResults).toBe(5);
  });
});
