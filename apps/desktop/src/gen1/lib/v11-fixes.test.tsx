/**
 * v11.0 field-bug pins — the user's direction (2026-12-24):
 * "Tavily recharch er jaygay openrouter er API boasate cai mane internet recharch
 * ta openrouter samlabe" — internet research must run through OpenRouter.
 *
 *  1. the Providers page shows "Internet research — OpenRouter", the Tavily
 *     card is gone (it never powered anything in AURA — research was keyless
 *     DDG — so nothing is lost);
 *  2. research.maxResults defaults to 8 and reaches the runtime config push;
 *  3. the research Test button performs a REAL OpenRouter web search through
 *     the host and reports sources like STONIC does;
 *  4. the dashboard headlines message names OpenRouter, not Tavily;
 *  5. research is "configured" in System Status when the OpenRouter key is set.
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

describe('v11.0 — internet research is OpenRouter now', () => {
  it('the research card replaced Tavily on the Providers page', async () => {
    const r = await api('GET', '/v1/settings');
    gen1store.set({ settings: r.data.settings, secrets: {} });
    render(<SettingsPage />);
    expect(screen.getByText('Internet research — OpenRouter')).toBeTruthy();
    expect(screen.queryByText('Tavily — internet research')).toBeNull();
    // Bangla hint says where the key comes from — no separate Tavily key needed
    expect(screen.getByText(/উপরের OpenRouter কার্ডে দেওয়া key-টাই এখানেও ব্যবহৃত হয়/)).toBeTruthy();
    // default max results is 8, shown in the field
    expect(screen.getByDisplayValue('8')).toBeTruthy();
  });

  it('research.maxResults defaults to 8 and rides the runtime config push', async () => {
    withTauri(async (cmd, args) => { invoked.push({ cmd, args }); return { ok: true }; });
    const r = await api('GET', '/v1/settings');
    expect(r.data.settings.providers.research.maxResults).toBe(8);
    await api('PUT', '/v1/settings', { providers: { research: { maxResults: 3 } } });
    const call = invoked.find((c) => c.cmd === 'save_provider_config');
    expect((call?.args as { config: Record<string, unknown> }).config.research).toEqual({ maxResults: 3 });
  });

  it('Test research runs a real web search and reports sources', async () => {
    withTauri(async (cmd, args) => {
      invoked.push({ cmd, args });
      if (cmd === 'save_provider_config') return { ok: true };
      if (cmd === 'provider_connection_test') {
        expect(args).toMatchObject({ provider: 'research' });
        return { ok: true, latency_ms: 900, detail: 'Web search returned 3 source(s).', error: null, live_models: null, models_error: null };
      }
      return { ok: true };
    });
    const r = await api('GET', '/v1/settings');
    gen1store.set({ settings: r.data.settings, secrets: {} });
    render(<SettingsPage />);
    const buttons = screen.getAllByRole('button', { name: 'Test connection' });
    expect(buttons.length).toBe(5); // nemotron, groq, openrouter, geminiLive, research
    fireEvent.click(buttons[4] as HTMLElement);
    expect(await screen.findByText(/OK · 900 ms · Web search returned 3 source\(s\)\./)).toBeTruthy();
  });

  it('headlines now ask for an OpenRouter key, and are configured once it is set', async () => {
    const before = await api('GET', '/v1/headlines');
    expect(before.data.configured).toBe(false);
    // save an OpenRouter key (host faked)
    withTauri(async (cmd) => { invoked.push({ cmd }); return { ok: true }; });
    await api('PUT', '/v1/secrets/openrouter', { value: 'sk-or-test-0123456789' });
    const after = await api('GET', '/v1/headlines');
    expect(after.data.configured).toBe(true);
  });

  it('System Status marks research configured from the OpenRouter key', async () => {
    withTauri(async (cmd) => { invoked.push({ cmd }); return { ok: true }; });
    await api('PUT', '/v1/secrets/openrouter', { value: 'sk-or-test-0123456789' });
    const st = await api('GET', '/v1/status');
    expect(st.data.providers.research.configured).toBe(true);
    expect(st.data.providers.research.reason).toBe('');
    // and Tavily no longer appears in the status list
    expect(st.data.providers.tavily).toBeUndefined();
  });
});
