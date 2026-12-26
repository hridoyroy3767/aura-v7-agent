/**
 * v13.24 — memory Phase 2 surface: real vector stats on the Memory page,
 * honest reindex (backfill), Settings → Memory prefs mirrored into the
 * runtime, and the voice automatic-extraction hook (final USER words only).
 * Chain: shim → bridge backend → fake MemoryManage transport.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { installGen1Bridge } from './shim';
import { setTransport } from '../../bridge/backend';
import { emit } from '../../bridge/events';
import type { Transport } from '../../lib/ipc';

interface Mem { id: string; kind: string; text: string; created_at: number; provenance: string; confidence: number }
const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];
let mems: Mem[] = [];
let seq = 0;
let vectorEnabled = true;
let lastPrefs: Record<string, unknown> | null = null;

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'MemoryManage') {
      const action = String(payload.action ?? '');
      const pub = (m: Mem) => ({ id: m.id, kind: m.kind, text: m.text, created_at: m.created_at, provenance: m.provenance, confidence: m.confidence });
      if (action === 'list') {
        return { v: 7, id: 'm', op, ok: true, result: { items: [...mems].reverse().map(pub) } } as never;
      }
      if (action === 'remember') {
        const m: Mem = { id: `m-${++seq}`, kind: String(payload.kind ?? 'fact'), text: String(payload.text ?? ''), created_at: 1760000000 + seq, provenance: 'user_explicit', confidence: 1 };
        mems.push(m);
        return { v: 7, id: 'm', op, ok: true, result: { memory_id: m.id, item: pub(m) } } as never;
      }
      if (action === 'stats') {
        return { v: 7, id: 'm', op, ok: true, result: { stats: { enabled: vectorEnabled, model: vectorEnabled ? 'fake-embed' : null, indexed: vectorEnabled ? mems.length : 0, total: mems.length } } } as never;
      }
      if (action === 'reindex') {
        return { v: 7, id: 'm', op, ok: true, result: { stats: { enabled: vectorEnabled, model: vectorEnabled ? 'fake-embed' : null, indexed: vectorEnabled ? mems.length : 0, total: mems.length, backfilled: vectorEnabled ? mems.length : 0, mode: vectorEnabled ? 'hybrid' : 'lexical' } } } as never;
      }
      if (action === 'prefs') {
        lastPrefs = { ...payload };
        return { v: 7, id: 'm', op, ok: true, result: { prefs: { automatic: payload.automatic ?? true, categories: payload.categories ?? [], retention_days: payload.retention_days ?? 0 } } } as never;
      }
      if (action === 'extract') {
        return { v: 7, id: 'm', op, ok: true, result: { scheduled: true } } as never;
      }
      return { v: 7, id: 'm', op, ok: true, result: { items: [] } } as never;
    }
    return { v: 7, id: 'x', op, ok: true, result: { ok: true, configured: false, data: {} } } as never;
  },
};

function bridge() {
  return (window as unknown as { aura: { api(m: string, p: string, b?: unknown): Promise<{ status: number; data: any }> } }).aura;
}
const memCalls = (action: string) => calls.filter((c) => c.op === 'MemoryManage' && c.payload.action === action);

beforeAll(() => {
  setTransport(stub);
  installGen1Bridge();
});

beforeEach(() => {
  calls.length = 0;
  mems = [];
  seq = 0;
  vectorEnabled = true;
  lastPrefs = null;
  window.localStorage.clear();
});

describe('v13.24 memory Phase 2 surface', () => {
  it('page vector chip reflects real stats (enabled + indexed), lexical reason when not', async () => {
    await bridge().api('POST', '/v1/memory', { content: 'রং নীল পছন্দ' });
    await bridge().api('POST', '/v1/memory', { content: 'চা পছন্দ' });
    const on = await bridge().api('GET', '/v1/memory');
    expect(on.data.vector).toMatchObject({ available: true, indexed: 2 });

    vectorEnabled = false;
    const off = await bridge().api('GET', '/v1/memory');
    expect(off.data.vector.available).toBe(false);
    expect(String(off.data.vector.reason)).toContain('keywords');
    expect(memCalls('stats').length).toBeGreaterThanOrEqual(2);
  });

  it('reindex reports the runtime backfill honestly (hybrid vs lexical)', async () => {
    await bridge().api('POST', '/v1/memory', { content: 'একটা তথ্য' });
    const on = await bridge().api('POST', '/v1/memory/reindex');
    expect(on.status).toBe(200);
    expect(on.data).toMatchObject({ mode: 'hybrid', indexed: 1, total: 1, backfilled: 1 });

    vectorEnabled = false;
    const off = await bridge().api('POST', '/v1/memory/reindex');
    expect(off.data).toMatchObject({ mode: 'lexical', indexed: 0, total: 1 });
    expect(memCalls('reindex')).toHaveLength(2);
  });

  it('automatic memories carry their source label; explicit ones stay clean', async () => {
    mems.push({ id: 'a1', kind: 'fact', text: 'স্বয়ংক্রিয়ভাবে শেখা তথ্য', created_at: 1760000001, provenance: 'automatic', confidence: 0.9 });
    mems.push({ id: 'u1', kind: 'fact', text: 'নিজে লেখা তথ্য', created_at: 1760000002, provenance: 'user_explicit', confidence: 1 });
    const list = await bridge().api('GET', '/v1/memory');
    const byId = Object.fromEntries(list.data.items.map((m: any) => [m.id, m]));
    expect(byId.a1.source_type).toBe('automatic');
    expect(byId.u1.source_type).toBeUndefined();
  });

  it('Settings → Memory saves mirror automatic/categories/retention into the runtime', async () => {
    const r = await bridge().api('PUT', '/v1/settings', { memory: { automatic: false, categories: ['semantic'], retentionDays: 30 } });
    expect(r.status).toBe(200);
    await vi.waitFor(() => {
      expect(lastPrefs).toMatchObject({ action: 'prefs', automatic: false, categories: ['semantic'], retention_days: 30 });
    });
  });

  it('final USER voice words trigger automatic extraction; partials and assistant words never do', async () => {
    emit('voice', { type: 'transcript', role: 'user', text: 'আমার প্রিয় রং নীল', final: false });
    emit('voice', { type: 'transcript', role: 'assistant', text: 'বুঝেছি বাবু, মনে রাখলাম', final: true });
    expect(memCalls('extract')).toHaveLength(0);

    emit('voice', { type: 'transcript', role: 'user', text: 'আমার প্রিয় রং নীল, আমি চা পছন্দ করি', final: true });
    await vi.waitFor(() => {
      expect(memCalls('extract')).toHaveLength(1);
    });
    expect(memCalls('extract')[0]?.payload.text).toContain('প্রিয় রং নীল');
  });
});
