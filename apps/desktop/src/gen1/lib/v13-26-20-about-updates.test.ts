/**
 * v13.26.20 — About & updates tells the truth in every shell:
 *  - desktop host + packaged are PROBED (__TAURI__ presence), not the old
 *    hardcoded "Tauri 2 (WebView2)" — a browser preview says so honestly;
 *  - the installer filename is derived from the live version string;
 *  - "releases page" opens the REAL GitHub releases URL — via the host
 *    opener when installed, via a browser tab in a plain preview.
 * (The "(with a backup)" + bundled-documents claims are pinned in
 * tests/test_v13_26_20_about_updates.py.)
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { installGen1Bridge } from './shim';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

const stub: Transport = {
  kind: 'tauri',
  async call(op: string) {
    return { v: 7, id: 'x', op, ok: true, result: { ok: true } } as never;
  },
} as Transport;

function aura() {
  return (window as unknown as { aura: any }).aura;
}

beforeAll(() => {
  setTransport(stub);
  installGen1Bridge();
});

afterEach(() => {
  delete (globalThis as unknown as { __TAURI__?: unknown }).__TAURI__;
  vi.restoreAllMocks();
});

describe('v13.26.20 about & updates', () => {
  it('web preview: probed facts say development build + web preview (no fake Tauri)', async () => {
    const i = await aura().info();
    expect(i.version).toMatch(/^\d+\.\d+\.\d+$/);
    expect(i.packaged).toBe(false);
    expect(i.shell).toContain('Web preview');
    expect(i.shell).not.toBe('Tauri 2 (WebView2)');
    expect(i.platform).toBeTruthy();
  });

  it('installed app: __TAURI__ present → packaged + Tauri shell', async () => {
    (globalThis as unknown as { __TAURI__: unknown }).__TAURI__ = {
      core: { invoke: vi.fn(async () => true) },
      event: { emit: vi.fn(() => undefined), listen: vi.fn(() => undefined) },
    };
    const i = await aura().info();
    expect(i.packaged).toBe(true);
    expect(i.shell).toBe('Tauri 2 (WebView2)');
  });

  it('releases page in a preview opens the real URL in a tab', async () => {
    const opened: Array<[string, string]> = [];
    vi.spyOn(window, 'open').mockImplementation(((u: string, t: string) => {
      opened.push([u, t]);
      return null;
    }) as never);
    const ok = await aura().openReleases();
    expect(ok).toBe(true);
    expect(opened).toEqual([
      ['https://github.com/hridoyroy3767/aura-v7-agent/releases', '_blank'],
    ]);
  });

  it('releases page on desktop goes through the host opener with the same URL', async () => {
    const calls: Array<{ name: string; args: any }> = [];
    (globalThis as unknown as { __TAURI__: unknown }).__TAURI__ = {
      core: {
        invoke: vi.fn(async (name: string, args: Record<string, unknown>) => {
          calls.push({ name, args });
          return true;
        }),
      },
      event: { emit: vi.fn(() => undefined), listen: vi.fn(() => undefined) },
    };
    const opened = vi.spyOn(window, 'open').mockImplementation((() => null) as never);
    const ok = await aura().openReleases();
    expect(ok).toBe(true);
    expect(calls).toEqual([{
      name: 'open_url',
      args: { url: 'https://github.com/hridoyroy3767/aura-v7-agent/releases' },
    }]);
    expect(opened).not.toHaveBeenCalled();
  });

  it('installer filename derives from the version (settings source pin)', () => {
    const src = readFileSync(
      resolve(__dirname, '../pages/settings.tsx'), 'utf-8',
    );
    expect(src).toContain('AURA_{i.version}_x64-setup.exe');
  });
});
