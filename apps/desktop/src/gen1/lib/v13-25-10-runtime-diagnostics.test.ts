/**
 * v13.25.10 — System Status diagnostics are derived, never hardcoded:
 *  - tools counts come from the generated registry (85 / 84 / 9 / 1),  // v13.26.26: +2
 *    not the old fake "46/46";
 *  - vector state comes from the runtime stats probe (enabled / indexed /
 *    total / last_indexed_at), with an honest keyword-only explanation;
 *  - agent RSS + python version are real runtime facts or null — never 0;
 *  - network throughput is not measured anywhere → null, not fake 0 KB/s;
 *  - partial failures degrade only their own block (a dead stats probe
 *    must not blank tools/cpu, and vice versa).
 * Chain: /v1/status (shim) → /status (bridge buildStatus) → ToolInvoke
 * get_system_status + MemoryManage stats (fake transport).
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { installGen1Bridge } from './shim';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

let statsDown = false;
let statusDown = false;
let rssPresent = true;

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    if (op === 'HealthProbe') {
      return { v: 7, id: 'h', op, ok: true, result: { checks: { providers_configured: 1 } } } as never;
    }
    if (op === 'ToolInvoke') {
      if (statusDown) {
        return { v: 7, id: 't', op, ok: false, result: null, error: { code: 'E_RUNTIME_DOWN', message: 'down' } } as never;
      }
      const data: Record<string, unknown> = {
        cpu_percent: 12, ram_percent: 34, memory_percent: 34, memory_used_gb: 4,
        memory_total_gb: 16, disk_percent: 50, battery_percent: 80,
        disk_free_bytes: 500_000_000_000, disk_total_bytes: 1_000_000_000_000,
        python_version: '3.11.9',
      };
      if (rssPresent) data.process_rss_mb = 123.4;
      return { v: 7, id: 't', op, ok: true, result: { verb: 'get_system_status', ok: true, data } } as never;
    }
    if (op === 'MemoryManage') {
      const action = String(payload.action ?? '');
      if (action === 'stats') {
        if (statsDown) {
          return { v: 7, id: 'm', op, ok: false, result: null, error: { code: 'E_RUNTIME_DOWN', message: 'down' } } as never;
        }
        return {
          v: 7, id: 'm', op, ok: true,
          result: { stats: { enabled: true, model: 'gemini-embedding-001', indexed: 7, total: 10, last_indexed_at: 1760000000 } },
        } as never;
      }
      if (action === 'list') {
        return { v: 7, id: 'm', op, ok: true, result: { items: [] } } as never;
      }
    }
    return { v: 7, id: 'x', op, ok: true, result: { ok: true, configured: false, data: {} } } as never;
  },
};

function bridge() {
  return (window as unknown as { aura: { api(m: string, p: string, b?: unknown): Promise<{ status: number; data: any }> } }).aura;
}
const status = async () => (await bridge().api('GET', '/v1/status')).data;

beforeAll(() => {
  setTransport(stub);
  installGen1Bridge();
});

beforeEach(() => {
  statsDown = false;
  statusDown = false;
  rssPresent = true;
  window.localStorage.clear();
});

describe('v13.25.10 runtime diagnostics', () => {
  it('tools counts are derived from the real registry, not hardcoded 46', async () => {
    const d = await status();
    expect(d.tools.registered).toBe(85);  // v13.26.26: +2 field verbs
    expect(d.tools.available).toBe(84);  // v13.26.26: +2 voice verbs
    expect(d.tools.restricted).toBe(9);
    expect(d.tools.denied).toBe(1);
  });

  it('vector state is the runtime probe truth (enabled/indexed/total/last)', async () => {
    const d = await status();
    expect(d.memory_store.vectors.available).toBe(true);
    expect(d.memory_store.vectors.indexed).toBe(7);
    expect(d.memory_store.vectors.model).toBe('gemini-embedding-001');
    expect(d.memory_store.vectors.total).toBe(10);
    expect(d.memory_store.vectors.last_indexed_at).toBe(1760000000);
  });

  it('agent RSS + python version are real values; network honestly null', async () => {
    const d = await status();
    expect(d.app.agent_rss_mb).toBe(123.4);
    expect(d.app.python).toBe('3.11.9');
    expect(d.network.down_kbps).toBeNull();
    expect(d.network.up_kbps).toBeNull();
    expect(d.disk.free_gb).toBe(500);
    expect(d.disk.total_gb).toBe(1000);
    // v13.26.18: probed, not hardcoded — jsdom has no host, so the honest
    // state here is "NOT saved"; on desktop the probe names the real store.
    expect(d.secret_protection).toMatch(/Windows Credential Manager|NOT saved/);
    expect(d.secret_protection).toContain('local encrypted');
  });

  it('missing RSS from the runtime reads null — never a fake 0', async () => {
    rssPresent = false;
    const d = await status();
    expect(d.app.agent_rss_mb).toBeNull();
  });

  it('degraded runtime: cpu/memory become null, vectors stay real (partial failure)', async () => {
    statusDown = true;
    const d = await status();
    expect(d.cpu.percent).toBeNull();
    expect(d.memory.used_gb).toBeNull();
    expect(d.memory_store.vectors.available).toBe(true);
    expect(d.tools.registered).toBe(85);  // v13.26.26: +2 field verbs
  });

  it('dead stats probe: vectors degrade alone with an honest reason, tools unaffected', async () => {
    statsDown = true;
    const d = await status();
    expect(d.memory_store.vectors.available).toBe(false);
    expect(d.memory_store.vectors.reason).toContain('did not answer');
    expect(d.cpu.percent).toBe(12);
    expect(d.tools.registered).toBe(85);  // v13.26.26: +2 field verbs
  });
});
