import { beforeEach, describe, expect, it } from 'vitest';
import { handleApi, setTransport, calendarText } from './backend';
import { validate, type Transport } from '../lib/ipc';

const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];
let stubProvidersConfigured = 1;
let stubScreenOk = true;

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'HealthProbe') {
      return { v: 7, id: 'h', op, ok: true, result: {
        alive: true, checks: { store: true, policy: true, providers_configured: stubProvidersConfigured }, mode: 'test',
      } } as never;
    }
    if (op === 'ToolInvoke') {
      return { v: 7, id: 't', op, ok: true, result: {
        verb: payload.verb, ok: true, data: { cpu_percent: 12, memory_percent: 34, memory_used_gb: 4,
          memory_total_gb: 16, disk_percent: 50 }, ms: 1, verified: true,
      } } as never;
    }
    if (op === 'UserCommand') {
      return { v: 7, id: 'u', op, ok: true, result: {
        task_id: 't', state: 'completed',
        evidence: { verb: 'answer', ok: true, data: { message: 'ঠিক আছে' }, ms: 1, verified: true },
      } } as never;
    }
    if (op === 'MemoryManage') {
      if (payload.action === 'remember') return { v: 7, id: 'm', op, ok: true, result: { memory_id: 'mem-9' } } as never;
      if (payload.action === 'search') {
        return { v: 7, id: 'm', op, ok: true, result: { items: [
          { id: 'm-1', text: 'নাম: হৃদয়', confidence: 0.92 },
          { id: 'm-2', text: 'পছন্দ: বাংলা', confidence: 0.81 },
        ] } } as never;
      }
      return { v: 7, id: 'm', op, ok: true, result: { items: [] } } as never;
    }
    if (op === 'ScreenPreview') {
      return stubScreenOk
        ? ({ v: 7, id: 's', op, ok: true, result: { image_b64: 'aGVsbG8=', width: 2, height: 1 } } as never)
        : ({ v: 7, id: 's', op, ok: false, result: null, error: { code: 'E_RUNTIME_DOWN', message: 'sidecar is down' } } as never);
    }
    return { v: 7, id: 'x', op, ok: true, result: { verb: String(payload.verb ?? ''), ok: true, data: {} } } as never;
  },
};

beforeEach(() => {
  window.localStorage.clear();
  calls.length = 0;
  stubProvidersConfigured = 1;
  stubScreenOk = true;
  setTransport(stub);
});

describe('bridge backend', () => {
  it('serves the complete AURA settings schema (11 categories)', async () => {
    const res = await handleApi('GET', '/config');
    const body = res.body as { schema: { properties: Record<string, { category?: string }> }; values: Record<string, unknown>; credential_required: boolean };
    const categories = new Set(Object.values(body.schema.properties).map((f) => f.category).filter(Boolean));
    expect(categories.size).toBe(11);
    expect(categories.has('AI & Providers')).toBe(true);
    expect(categories.has('Voice')).toBe(true);
    expect(body.values.reduced_motion).toBe(false);
    expect(body.values.interface_density).toBe('comfortable');
    expect(body.credential_required).toBe(true);
  });

  it('persists PATCHed config values and rejects unknown keys', async () => {
    await handleApi('PATCH', '/config', JSON.stringify({ reduced_motion: true }));
    const res = await handleApi('GET', '/config');
    expect((res.body as { values: Record<string, unknown> }).values.reduced_motion).toBe(true);
    const bad = await handleApi('PATCH', '/config', JSON.stringify({ nope: 1 }));
    expect(bad.status).toBe(422);
  });

  it('refuses memory without explicit confirmation, stores it with consent', async () => {
    const refused = await handleApi('POST', '/records/memory', JSON.stringify({ title: 'hi', content: 'x', confirm_memory: false }));
    expect(refused.status).toBe(422);
    expect(calls.filter((c) => c.op === 'MemoryManage')).toHaveLength(0);
    const accepted = await handleApi('POST', '/records/memory', JSON.stringify({ title: 'আমার নাম', content: 'হৃদয়', confirm_memory: true }));
    expect(accepted.status).toBe(200);
    const add = calls.find((c) => c.op === 'MemoryManage' && c.payload.action === 'remember');
    expect(add?.payload.consent ?? false).toBe(true);
  });

  it('lists memory records through the runtime', async () => {
    const res = await handleApi('GET', '/records/memory');
    expect(res.status).toBe(200);
    expect(Array.isArray(res.body)).toBe(true);
  });

  it('MEDIA LINK capture runs ScreenPreview and returns the base64 image (v13.12)', async () => {
    const res = await handleApi('POST', '/v1/computer/screenshot', JSON.stringify({}));
    expect(res.status).toBe(200);
    const body = res.body as { image_b64: string; width: number; height: number };
    expect(body.image_b64).toBe('aGVsbG8=');
    expect(body.width).toBe(2);
    expect(calls.some((c) => c.op === 'ScreenPreview')).toBe(true);
  });

  it('MEDIA LINK capture is honest when the runtime is unavailable (v13.12)', async () => {
    stubScreenOk = false;
    const res = await handleApi('POST', '/v1/computer/screenshot', JSON.stringify({}));
    expect(res.status).toBe(501);
    const body = res.body as { error: { code: string; settings_link?: string } };
    expect(body.error.code).toBe('NOT_AVAILABLE');
    expect(body.error.settings_link).toBe('pc-control');
  });

  it('answers /status with metrics and provider health', async () => {
    const res = await handleApi('GET', '/status');
    const body = res.body as { metrics: { cpu_percent: number }; checks: Array<{ id: string }>; counts: { notes: number } };
    expect(body.metrics.cpu_percent).toBe(12);
    expect((body.checks[0] as { id: string }).id).toBe('llm');
    expect(body.counts.notes).toBe(0);
  });

  it('turns the /status chat suggestion into a real summary', async () => {
    const res = await handleApi('POST', '/chat', JSON.stringify({ content: '/status', session_id: 's1' }));
    const message = res.body as { role: string; content: string };
    expect(message.role).toBe('assistant');
    expect(message.content).toContain('CPU 12%');
  });

  it('runs a chat turn through the runtime and stores both messages', async () => {
    const res = await handleApi('POST', '/chat', JSON.stringify({ content: 'হ্যালো', session_id: 's1' }));
    expect((res.body as { content: string }).content).toContain('ঠিক আছে');
    const history = await handleApi('GET', '/chat/s1');
    expect((history.body as unknown[]).length).toBe(2);
  });

  it('creates notes locally with delete confirmation, while tasks come from the runtime (v13.0)', async () => {
    await handleApi('POST', '/records/notes', JSON.stringify({ title: 'note-1', content: 'body' }));
    const notes = await handleApi('GET', '/records/notes');
    const note = (notes.body as Array<{ id: string }>)[0] as { id: string };
    const unconfirmed = await handleApi('DELETE', `/records/notes/${note.id}`);
    expect(unconfirmed.status).toBe(400);
    const confirmed = await handleApi('DELETE', `/records/notes/${note.id}`, undefined, { 'X-Aura-Confirm': 'delete' });
    expect(confirmed.status).toBe(200);
    // tasks are the runtime's own records — the bridge asks TaskList, never the local store
    const tasks = await handleApi('GET', '/records/tasks');
    expect(tasks.status).toBe(200);
    expect(calls.some((c) => c.op === 'TaskList')).toBe(true);
  });

  it('exports active reminders as a calendar blob', async () => {
    await handleApi('POST', '/schedules', JSON.stringify({ title: 'মিটিং', due_at: new Date(Date.now() + 3600_000).toISOString(), interval_seconds: null }));
    expect(calendarText()).toContain('SUMMARY:মিটিং');
  });

  it('never sends the memory flag alone — the contract pairs it with explicit ids', async () => {
    const res = await handleApi('POST', '/chat', JSON.stringify({ content: 'আমার নাম কী?', session_id: 's-mem' }));
    expect((res.body as { content: string }).content).toContain('ঠিক আছে');
    const turn = calls.find((c) => c.op === 'UserCommand');
    // memory is on → the saved-memory search rides along as explicit 1–3 ids
    expect(turn?.payload.use_memory_context).toBe(true);
    expect(turn?.payload.memory_ids).toEqual(['m-1', 'm-2']);
    expect(validate('UserCommand', turn?.payload ?? {})).toBeNull();
    expect(calls.some((c) => c.op === 'MemoryManage' && c.payload.action === 'search')).toBe(true);
  });

  it('respects the Memory switch when running a chat turn', async () => {
    await handleApi('PATCH', '/config', JSON.stringify({ memory_enabled: false }));
    await handleApi('POST', '/chat', JSON.stringify({ content: 'হ্যালো', session_id: 's2' }));
    const turn = calls.find((c) => c.op === 'UserCommand');
    expect(turn?.payload.use_memory_context).toBe(false);
    expect(turn?.payload.memory_ids).toBeUndefined();
    expect(validate('UserCommand', turn?.payload ?? {})).toBeNull();
    expect(calls.some((c) => c.op === 'MemoryManage' && c.payload.action === 'search')).toBe(false);
  });

  it('voice start tells the truth about its gates (consent first, then the key)', async () => {
    let res = await handleApi('POST', '/voice/start', JSON.stringify({}));
    let body = res.body as { state: string; detail: string };
    expect(body.state).toBe('error');
    expect(body.detail).toContain('Allow cloud voice');
    await handleApi('PATCH', '/config', JSON.stringify({ voice_cloud_consent: true }));
    stubProvidersConfigured = 0; // runtime says: no key in the keyring
    res = await handleApi('POST', '/voice/start', JSON.stringify({}));
    body = res.body as { state: string; detail: string };
    expect(body.state).toBe('error');
    expect(body.detail).toContain('Gemini API key');
    stubProvidersConfigured = 1; // key present → the start command may proceed
    res = await handleApi('POST', '/voice/start', JSON.stringify({}));
    expect((res.body as { state: string }).state).toBe('connecting');
  });

  it('respects proactive, quiet-hours and gaming switches for notices', async () => {
    await handleApi('POST', '/triggers', JSON.stringify({ name: 'টাস্ক শেষ', kind: 'task_completed' }));
    await handleApi('PATCH', '/config', JSON.stringify({ proactive_enabled: false }));
    await handleApi('POST', '/chat', JSON.stringify({ content: 'হ্যালো', session_id: 's3' }));
    let notices = (await handleApi('GET', '/notifications')).body as unknown[];
    expect(notices.length).toBe(0);
    await handleApi('PATCH', '/config', JSON.stringify({ proactive_enabled: true, quiet_start: 0, quiet_end: 0 }));
    await handleApi('POST', '/chat', JSON.stringify({ content: 'আবার', session_id: 's3' }));
    notices = (await handleApi('GET', '/notifications')).body as unknown[];
    expect(notices.length).toBe(1);
  });

  it('404s unknown endpoints with a readable message', async () => {
    const res = await handleApi('GET', '/nope');
    expect(res.status).toBe(404);
    expect(String((res.body as { detail: string }).detail)).toContain('/nope');
  });
});
