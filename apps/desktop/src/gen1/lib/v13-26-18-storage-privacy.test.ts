/**
 * v13.26.18 — Storage & privacy page, made truthful:
 *  - the data folder shows the REAL path from the Rust host (not the old
 *    hardcoded placeholder), and OPEN actually opens it;
 *  - secret protection is PROBED from the credential store, never a
 *    hardcoded claim;
 *  - diagnostics preview/export are redacted for real (the page promises
 *    "redacted by default" — tokens/keys/emails never leave the page).
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { installGen1Bridge } from './shim';
import { emit } from '../../bridge/events';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

const stub: Transport = {
  kind: 'tauri',
  async call(op: string) {
    return { v: 7, id: 'x', op, ok: true, result: { ok: true } } as never;
  },
} as Transport;

const hostCalls: Array<{ name: string; args: Record<string, unknown> }> = [];
function installHostStub(): void {
  (globalThis as unknown as { __TAURI__: unknown }).__TAURI__ = {
    core: {
      invoke: vi.fn(async (name: string, args: Record<string, unknown>) => {
        hostCalls.push({ name, args });
        if (name === 'data_folder_path') return 'C:\\Users\\tester\\.aura';
        if (name === 'secret_protection_status') return 'windows-credential-manager';
        if (name === 'open_data_folder') return 'C:\\Users\\tester\\.aura';
        return true;
      }),
    },
    event: { emit: vi.fn(() => undefined), listen: vi.fn(() => undefined) },
  };
}

function aura() {
  return (window as unknown as { aura: {
    api(m: string, p: string, b?: unknown): Promise<{ status: number; data: any }>;
    openDataFolder(): Promise<string>;
  } }).aura;
}

beforeAll(() => {
  setTransport(stub);
  installHostStub();
  installGen1Bridge();
});

beforeEach(() => {
  hostCalls.length = 0;
  window.localStorage.clear();
});

describe('Storage & privacy truthfulness', () => {
  it('shows the real data folder path from the host', async () => {
    const r = await aura().api('GET', '/v1/settings');
    expect(r.data.data_root).toBe('C:\\Users\\tester\\.aura');
    expect(r.data.data_root).not.toContain('(per-user)');
    // first GET performs the probes (they are cached afterwards by design)
    expect(hostCalls.some((c) => c.name === 'data_folder_path')).toBe(true);
    expect(hostCalls.some((c) => c.name === 'secret_protection_status')).toBe(true);
  });

  it('reports the probed credential-store status, not a hardcoded claim', async () => {
    const r = await aura().api('GET', '/v1/settings');
    expect(r.data.secret_protection).toBe('windows-credential-manager');
    // (probe itself asserted in the first test — it is cached by design)
  });

  it('OPEN actually opens the folder through the host', async () => {
    const path = await aura().openDataFolder();
    expect(path).toBe('C:\\Users\\tester\\.aura');
    expect(hostCalls.some((c) => c.name === 'open_data_folder')).toBe(true);
  });

  it('diagnostics preview redacts tokens, keys and emails from logs', async () => {
    emit('events', {
      type: 'conversation',
      payload: { role: 'user', content: 'my key is sk-abcdefgh12345678 and mail test@example.com token=abc123secret' },
    });
    const r = await aura().api('POST', '/v1/diagnostics/preview', {});
    const asText = JSON.stringify(r.data);
    expect(asText).not.toContain('sk-abcdefgh12345678');
    expect(asText).not.toContain('test@example.com');
    expect(asText).not.toContain('abc123secret');
    expect(asText).toContain('[redacted]');
    expect(r.data.redacted).toBe(true);
  });

  it('diagnostics export answers honestly about the download', async () => {
    const r = await aura().api('POST', '/v1/diagnostics/export', {});
    expect(r.status).toBe(200);
    // jsdom has no URL.createObjectURL → the honest fallback note, with no
    // fake "Saved to …" path; in the desktop webview it downloads for real.
    expect(String(r.data.note ?? '')).toMatch(/Download|Preview|downloaded/);
  });
});
