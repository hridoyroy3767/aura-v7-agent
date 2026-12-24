/**
 * v13.2 — light theme. The dark theme is the original STONIC look and stays the
 * default; the light theme is opt-in, persisted in the settings store, applied
 * through one attribute on <html>, and the orb stays visible on it.
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { DEFAULT_SETTINGS, installGen1Bridge } from './shim';
import { applyTheme, initTheme } from './store';
import { LOOKS, orbRgbForTheme } from './orb';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

const stub: Transport = {
  kind: 'tauri',
  async call(op: string) {
    return { v: 7, id: 'x', op, ok: true, result: { ok: true, configured: false, data: {} } } as never;
  },
};

function bridge() {
  return (window as unknown as { aura: { api(method: string, path: string, body?: unknown): Promise<{ status: number; data: any }> } }).aura;
}

beforeAll(() => {
  setTransport(stub);
  installGen1Bridge();
});

beforeEach(() => {
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
});

describe('light theme', () => {
  it('defaults to dark — the original STONIC look', async () => {
    expect(DEFAULT_SETTINGS.ui.theme).toBe('dark');
    const r = await bridge().api('GET', '/v1/settings');
    expect(r.data.settings.ui.theme).toBe('dark');
  });

  it('persists the light theme and serves it back', async () => {
    const put = await bridge().api('PUT', '/v1/settings', { ui: { theme: 'light' } });
    expect(put.status).toBe(200);
    expect(put.data.settings.ui.theme).toBe('light');
    const got = await bridge().api('GET', '/v1/settings');
    expect(got.data.settings.ui.theme).toBe('light');
    // a later unrelated settings change never resets the theme
    await bridge().api('PUT', '/v1/settings', { ui: { reducedMotion: true } });
    const again = await bridge().api('GET', '/v1/settings');
    expect(again.data.settings.ui.theme).toBe('light');
    expect(again.data.settings.ui.reducedMotion).toBe(true);
  });

  it('sanitises anything that is not light back to dark', async () => {
    await bridge().api('PUT', '/v1/settings', { ui: { theme: 'neon' } });
    const got = await bridge().api('GET', '/v1/settings');
    expect(got.data.settings.ui.theme).toBe('dark');
    window.localStorage.setItem('aura.gen1.v1', JSON.stringify({ settings: { ui: { theme: 42 } } }));
    const raw = await bridge().api('GET', '/v1/settings');
    expect(raw.data.settings.ui.theme).toBe('dark');
  });

  it('applyTheme drives the single attribute the CSS keys on', () => {
    applyTheme('light');
    expect(document.documentElement.dataset.theme).toBe('light');
    applyTheme('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
    applyTheme('anything-else');
    expect(document.documentElement.dataset.theme).toBe('dark');
  });

  it('initTheme applies the persisted theme before the first fetch', () => {
    window.localStorage.setItem('aura.gen1.v1', JSON.stringify({ settings: { ui: { theme: 'light' } } }));
    initTheme();
    expect(document.documentElement.dataset.theme).toBe('light');
    window.localStorage.clear();
    initTheme();
    expect(document.documentElement.dataset.theme).toBe('dark');   // default, never a flash
  });

  it('keeps the orb visible on the light theme without touching the dark one', () => {
    // dark theme: every look is exactly itself
    for (const look of Object.values(LOOKS)) {
      expect(orbRgbForTheme(look.rgb, false)).toEqual(look.rgb);
    }
    // light theme: bright particles (near-white SPEAKING, light cyan LISTENING) would
    // wash out on a white panel, so they are deepened; darker hues stay as they are
    expect(orbRgbForTheme([246, 252, 255], true)).toEqual([22, 52, 60]);
    expect(orbRgbForTheme([132, 221, 223], true)).toEqual([22, 52, 60]);
    expect(orbRgbForTheme([110, 118, 125], true)).toEqual([110, 118, 125]);
    expect(orbRgbForTheme([149, 68, 77], true)).toEqual([149, 68, 77]);   // ERROR red stays
    expect(orbRgbForTheme([97, 118, 200], true)).toEqual([97, 118, 200]); // EXECUTING blue stays
  });
});
