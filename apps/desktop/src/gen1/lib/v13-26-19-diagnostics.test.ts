/**
 * v13.26.19 — System Status cards show real per-field measurements:
 *  - the Windows runtime reports ram_percent + memory byte counts (NOT the
 *    frontend-only memory_percent/memory_used_gb keys the old code read) —
 *    the bridge converts bytes→GB and never fabricates a 0;
 *  - a missing measurement is null for THAT field only (no global blanking
 *    when overall health is degraded, no fake 0%);
 *  - network shows real cumulative adapter totals (MB since boot), with
 *    live throughput honestly unmeasured (null KB/s, never faked);
 *  - workers counts come from the runtime's own task records;
 *  - an unconfigured provider never shows a stale test's latency/error.
 * Chain: /v1/status (shim) → /status (bridge buildStatus) → ToolInvoke
 * get_system_status + TaskList (fake transport, real Windows key shape).
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { installGen1Bridge } from './shim';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

let cpuNull = false;
let taskRows: Array<Record<string, unknown>> = [
  { status: 'RUNNING' }, { status: 'QUEUED' }, { status: 'SUCCEEDED' },
];

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    if (op === 'HealthProbe') {
      return { v: 7, id: 'h', op, ok: true, result: { checks: { providers_configured: 1 } } } as never;
    }
    if (op === 'ToolInvoke') {
      // ONLY the real Windows backend keys — deliberately no memory_percent,
      // memory_used_gb or memory_total_gb (those never exist at runtime).
      const data: Record<string, unknown> = {
        cpu_percent: cpuNull ? null : 12,
        ram_percent: 34,
        memory_used_bytes: 5_400_000_000,
        memory_total_bytes: 16_000_000_000,
        disk_percent: 50,
        battery_percent: 80,
        disk_free_bytes: 500_000_000_000,
        disk_total_bytes: 1_000_000_000_000,
        uptime_seconds: 3600,
        net_sent_bytes: 123_400_000,
        net_recv_bytes: 987_600_000,
        network_connected: true,
        python_version: '3.11.9',
        process_rss_mb: 123.4,
      };
      return { v: 7, id: 't', op, ok: true, result: { verb: 'get_system_status', ok: true, data } } as never;
    }
    if (op === 'TaskList') {
      return { v: 7, id: 'tl', op, ok: true, result: { tasks: taskRows } } as never;
    }
    if (op === 'MemoryManage') {
      const action = String(payload.action ?? '');
      if (action === 'stats') {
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
  cpuNull = false;
  taskRows = [{ status: 'RUNNING' }, { status: 'QUEUED' }, { status: 'SUCCEEDED' }];
  window.localStorage.clear();
});

describe('v13.26.19 diagnostics finalize', () => {
  it('memory reads real ram_percent + byte-derived GB (no fake 0, no blank)', async () => {
    const d = await status();
    expect(d.memory.percent).toBe(34);
    expect(d.memory.used_gb).toBe(5.4);
    expect(d.memory.total_gb).toBe(16);
    expect(d.cpu.percent).toBe(12);
    expect(d.disk.free_gb).toBe(500);
    expect(d.disk.total_gb).toBe(1000);
    expect(d.app.python).toBe('3.11.9');
    expect(d.app.agent_rss_mb).toBe(123.4);
  });

  it('network shows cumulative MB totals; live throughput stays honestly null', async () => {
    const d = await status();
    expect(d.network.recv_mb).toBe(987.6);
    expect(d.network.sent_mb).toBe(123.4);
    expect(d.network.down_kbps).toBeNull();
    expect(d.network.up_kbps).toBeNull();
  });

  it('a missing CPU reading nulls only CPU — memory still shows', async () => {
    cpuNull = true;
    const d = await status();
    expect(d.cpu.percent).toBeNull();
    expect(d.memory.percent).toBe(34);
    expect(d.memory.used_gb).toBe(5.4);
  });

  it('workers are counted from the runtime task records, not a local cache', async () => {
    const d = await status();
    expect(d.workers.active_tasks).toBe(1);
    expect(d.workers.queued).toBe(1);
    taskRows = [];
    const d2 = await status();
    expect(d2.workers.active_tasks).toBe(0);
    expect(d2.workers.queued).toBe(0);
  });

  it('unconfigured provider hides a stale test result (no latency/error)', async () => {
    window.localStorage.setItem('providerTests', JSON.stringify({
      groq: { ok: false, latency_ms: 470, error: 'Model ID is not set.', at: 1760000000 },
    }));
    const d = await status();
    expect(d.providers.groq.configured).toBe(false);
    expect(d.providers.groq.status).toBe('unconfigured');
    expect(d.providers.groq.latency_ms).toBeNull();
    expect(d.providers.groq.error).toBeNull();
    expect(d.providers.groq.reason).toContain('No API key');
  });
});
