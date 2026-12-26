/**
 * v13.23 — the Memory page is wired to the runtime store (was browser-local).
 * Chain under test: /v1/memory (shim) → /records/memory (bridge backend) →
 * MemoryManage (fake transport with REAL in-memory semantics: kinds, consent,
 * search, soft forget). What the page adds is what chat/voice recall uses.
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { installGen1Bridge } from './shim';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

interface Mem { id: string; kind: string; text: string; created_at: number; provenance: string; confidence: number }
const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];
let mems: Mem[] = [];
let seq = 0;
let runtimeDown = false;

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'MemoryManage') {
      if (runtimeDown) {
        return { v: 7, id: 'm', op, ok: false, result: null, error: { code: 'E_RUNTIME_DOWN', message: 'sidecar is down' } } as never;
      }
      const action = String(payload.action ?? '');
      const pub = (m: Mem) => ({ id: m.id, kind: m.kind, text: m.text, created_at: m.created_at, provenance: m.provenance, confidence: m.confidence });
      if (action === 'list') {
        const limit = Number(payload.limit ?? 50);
        return { v: 7, id: 'm', op, ok: true, result: { items: [...mems].reverse().slice(0, limit).map(pub) } } as never;
      }
      if (action === 'search') {
        const q = String(payload.query ?? '').toLowerCase();
        const limit = Number(payload.limit ?? 10);
        return { v: 7, id: 'm', op, ok: true, result: { items: mems.filter((m) => m.text.toLowerCase().includes(q)).reverse().slice(0, limit).map(pub) } } as never;
      }
      if (action === 'remember') {
        const text = String(payload.text ?? '');
        if (/(password|api[_-]?key|token|secret)\s*(is|=|:)/i.test(text)) {
          return { v: 7, id: 'm', op, ok: false, result: null, error: { code: 'E_SCHEMA_INVALID', message: 'this looks like a password/key/token — secrets are never stored in memory' } } as never;
        }
        const m: Mem = { id: `m-${++seq}`, kind: String(payload.kind ?? 'fact'), text, created_at: 1760000000 + seq, provenance: 'user_explicit', confidence: 1 };
        mems.push(m);
        return { v: 7, id: 'm', op, ok: true, result: { memory_id: m.id, item: pub(m) } } as never;
      }
      if (action === 'edit') {
        const m = mems.find((x) => x.id === payload.memory_id);
        if (!m) return { v: 7, id: 'm', op, ok: true, result: { updated: false, item: null } } as never;
        m.text = String(payload.text ?? m.text);
        if (typeof payload.kind === 'string') m.kind = payload.kind;
        return { v: 7, id: 'm', op, ok: true, result: { updated: true, item: pub(m) } } as never;
      }
      if (action === 'stats') {
        return { v: 7, id: 'm', op, ok: true, result: { stats: { enabled: false, model: null, indexed: 0, total: mems.length } } } as never;
      }
      if (action === 'reindex') {
        return { v: 7, id: 'm', op, ok: true, result: { stats: { enabled: false, model: null, indexed: 0, total: mems.length, backfilled: 0, mode: 'lexical' } } } as never;
      }
      if (action === 'forget') {
        const before = mems.length;
        mems = mems.filter((x) => x.id !== payload.memory_id);
        return { v: 7, id: 'm', op, ok: true, result: { forgotten: mems.length < before } } as never;
      }
      return { v: 7, id: 'm', op, ok: false, result: null, error: { code: 'E_SCHEMA_INVALID', message: 'unknown memory action' } } as never;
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
  runtimeDown = false;
  window.localStorage.clear();
});

describe('v13.23 Memory page ↔ runtime store', () => {
  it('adds through the runtime with consent + mapped kind, lists back, never touches local storage', async () => {
    const add = await bridge().api('POST', '/v1/memory', { content: 'আমার নাম হৃদয়', type: 'preference' });
    expect(add.status).toBe(200);
    const remember = memCalls('remember');
    expect(remember).toHaveLength(1);
    expect(remember[0]?.payload.kind).toBe('preference');
    expect(remember[0]?.payload.consent).toBe(true);
    expect(remember[0]?.payload.text).toBe('আমার নাম হৃদয়');

    const list = await bridge().api('GET', '/v1/memory?limit=300');
    expect(list.status).toBe(200);
    expect(list.data.total).toBe(1);
    expect(list.data.items[0].content).toBe('আমার নাম হৃদয়');
    expect(list.data.items[0].memory_type).toBe('preference');
    expect(list.data.items[0].importance).toBe(1);
    expect(list.data.vector.available).toBe(false);
    expect(memCalls('list')[0]?.payload.limit).toBe(300);

    const stored = JSON.parse(window.localStorage.getItem('aura.gen1.v1') ?? '{}') as Record<string, unknown>;
    expect(stored.memory ?? []).toEqual([]);
  });

  it('maps every page type to a runtime kind and back', async () => {
    for (const t of ['semantic', 'preference', 'episodic', 'task_outcome']) {
      const r = await bridge().api('POST', '/v1/memory', { content: `fact-${t}`, type: t });
      expect(r.status).toBe(200);
    }
    expect(memCalls('remember').map((c) => c.payload.kind)).toEqual(['fact', 'preference', 'other', 'project']);
    const list = await bridge().api('GET', '/v1/memory');
    expect(list.data.items.map((m: any) => m.memory_type).sort()).toEqual(['episodic', 'preference', 'semantic', 'task_outcome']);
  });

  it('search delegates to the runtime; empty query costs no runtime call', async () => {
    await bridge().api('POST', '/v1/memory', { content: 'likes tea' });
    await bridge().api('POST', '/v1/memory', { content: 'likes coffee' });
    const r = await bridge().api('POST', '/v1/memory/search', { query: 'tea', limit: 40 });
    expect(r.status).toBe(200);
    expect(r.data.results).toHaveLength(1);
    expect(r.data.results[0].content).toBe('likes tea');
    expect(memCalls('search')).toHaveLength(1);

    const before = memCalls('search').length;
    const empty = await bridge().api('POST', '/v1/memory/search', { query: '   ' });
    expect(empty.data.results).toEqual([]);
    expect(memCalls('search')).toHaveLength(before);
  });

  it('PATCH edits and DELETE forgets in the runtime store', async () => {
    await bridge().api('POST', '/v1/memory', { content: 'old text' });
    const id = mems[0]?.id;
    const patched = await bridge().api('PATCH', `/v1/memory/${id}`, { content: 'new text' });
    expect(patched.status).toBe(200);
    expect(mems[0]?.text).toBe('new text');

    const del = await bridge().api('DELETE', `/v1/memory/${id}`);
    expect(del.status).toBe(200);
    expect(mems).toHaveLength(0);
    const list = await bridge().api('GET', '/v1/memory');
    expect(list.data.total).toBe(0);
  });

  it('clear forgets every runtime memory and reports the real count', async () => {
    await bridge().api('POST', '/v1/memory', { content: 'one' });
    await bridge().api('POST', '/v1/memory', { content: 'two' });
    await bridge().api('POST', '/v1/memory', { content: 'three' });
    const r = await bridge().api('POST', '/v1/memory/clear?confirm=true');
    expect(r.status).toBe(200);
    expect(r.data.deleted).toBe(3);
    expect(mems).toHaveLength(0);
    expect(memCalls('forget')).toHaveLength(3);
  });

  it('reindex is honest: lexical mode, real total, nothing forgotten', async () => {
    await bridge().api('POST', '/v1/memory', { content: 'keep me' });
    const r = await bridge().api('POST', '/v1/memory/reindex');
    expect(r.status).toBe(200);
    expect(r.data.mode).toBe('lexical');
    expect(r.data.total).toBe(1);
    expect(mems).toHaveLength(1);
    expect(memCalls('forget')).toHaveLength(0);
  });

  it('imports pre-wiring local memories once, then never again', async () => {
    window.localStorage.setItem('aura.gen1.v1', JSON.stringify({
      memory: [
        { id: 'old-1', content: 'পুরনো লেখা এক', memory_type: 'semantic', importance: 0.5, created_at: '2026-01-01T00:00:00.000Z' },
        { id: 'old-2', content: 'পুরনো লেখা দুই', memory_type: 'episodic', importance: 0.5, created_at: '2026-01-02T00:00:00.000Z' },
      ],
    }));
    const list = await bridge().api('GET', '/v1/memory');
    expect(list.data.total).toBe(2);
    expect(memCalls('remember')).toHaveLength(2);
    expect(memCalls('remember').map((c) => c.payload.kind).sort()).toEqual(['fact', 'other']);
    const stored = JSON.parse(window.localStorage.getItem('aura.gen1.v1') ?? '{}') as Record<string, unknown>;
    expect(stored.memory).toEqual([]);

    await bridge().api('GET', '/v1/memory');
    expect(memCalls('remember')).toHaveLength(2); // no duplicate import
  });

  it('a down runtime fails loudly (503), never as a fake empty list', async () => {
    runtimeDown = true;
    const list = await bridge().api('GET', '/v1/memory');
    expect(list.status).toBe(503);
    expect(list.data.error.code).toBe('E_RUNTIME_DOWN');
    const add = await bridge().api('POST', '/v1/memory', { content: 'anyone there?' });
    expect(add.status).toBe(503);
    expect(mems).toHaveLength(0);
  });

  it('refuses empty text and surfaces the runtime secret refusal', async () => {
    const empty = await bridge().api('POST', '/v1/memory', { content: '   ' });
    expect(empty.status).toBe(422);
    expect(memCalls('remember')).toHaveLength(0);

    const secret = await bridge().api('POST', '/v1/memory', { content: 'my password is hunter2' });
    expect(secret.status).toBe(422);
    expect(String(secret.data.error.message)).toContain('never stored');
    expect(mems).toHaveLength(0);
  });

  it('export returns the runtime memories; status counts them', async () => {
    await bridge().api('POST', '/v1/memory', { content: 'exportable fact' });
    const exp = await bridge().api('GET', '/v1/memory/export');
    expect(exp.status).toBe(200);
    expect(exp.data.items).toHaveLength(1);
    expect(exp.data.items[0].content).toBe('exportable fact');
    expect(exp.data.exported_at).toBeTruthy();

    const status = await bridge().api('GET', '/v1/status');
    expect(status.status).toBe(200);
    expect(status.data.memory_store.items).toBe(1);
  });
});
