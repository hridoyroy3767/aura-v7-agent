/**
 * v13.0 gap-wiring, pinned at the bridge:
 *  - the Skills page's registry is the REAL generated contract (72 verbs since v13.15),
 *  - the device self-test runs real ToolInvoke checks and reports honestly,
 *  - task detail for an unknown id is an honest 404.
 */
import { beforeEach, describe, expect, it } from 'vitest';
import { handleApi, setTransport, SKILLS } from './backend';
import type { Transport } from '../lib/ipc';

const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];
let selftestFailVerbs: string[] = [];

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'HealthProbe') {
      return { v: 7, id: 'h', op, ok: true, result: { alive: true, checks: { store: true, policy: true, providers_configured: 1 }, mode: 'test' } } as never;
    }
    if (op === 'MemoryManage') return { v: 7, id: 'm', op, ok: true, result: { items: [] } } as never;
    if (op === 'TaskList') {
      if (payload.task_id) return { v: 7, id: 'tl', op, ok: true, result: { task: null } } as never;
      return { v: 7, id: 'tl', op, ok: true, result: { tasks: [] } } as never;
    }
    if (op === 'ToolInvoke') {
      const verb = String(payload.verb);
      if (selftestFailVerbs.includes(verb)) {
        return { v: 7, id: 't', op, ok: true, result: { ok: false, verb, error: { code: 'E_TOOL_FAILED', message: `${verb} is unavailable on this device` } } } as never;
      }
      return { v: 7, id: 't', op, ok: true, result: { ok: true, verb, data: { cpu_percent: 12 }, ms: 3, verified: true } } as never;
    }
    return { v: 7, id: 'x', op, ok: true, result: {} } as never;
  },
};

beforeEach(() => {
  window.localStorage.clear();
  calls.length = 0;
  selftestFailVerbs = [];
  setTransport(stub);
});

describe('the real capability registry (Skills page source)', () => {
  it('serves the generated contract: 83 verbs, categories, risk classes, voice flags', async () => {
    const res = await handleApi('GET', '/registry');
    const body = res.body as { tools: Array<Record<string, unknown>>; voice: string[] };
    expect(body.tools.length).toBe(83);  // 49 model + 5 CUE + open_folder + 17 everyday (v13.15) + 3 recycle/shutdown (v13.15.1) + set_window_state (v13.17)
    const click = body.tools.find((t) => t.verb === 'screen_click');
    expect(click?.risk_class).toBe('R2');
    expect(click?.requires_approval).toBe(false);   // v13.14.2: no approval card anywhere
    expect(click?.category).toBe('Screen & vision');
    expect(body.voice.length).toBe(82);  // v13.16: every ALLOW verb rides voice; v13.17: +1; v13.18: +2 Office
    // v13.11 -> v13.25.3: the R2 screen verbs ride the voice path. Approval
    // is back ONLY for the five high-impact verbs ("smart" scope): trash,
    // send_message, submit_form, empty_recycle_bin, shutdown_pc park for a
    // human Allow/Deny; everything else is instant ALLOW; run_shell the
    // single DENY (R5). The class still describes the action.
    expect(body.voice).toContain('screen_click');
    expect(body.voice).toContain('screen_type');
    expect(body.voice).toContain('explain_screenshot');
    const explain = body.tools.find((t) => t.verb === 'explain_screenshot');
    expect(explain?.risk_class).toBe('R2');
    expect(explain?.verdict).toBe('ALLOW');
    expect(explain?.requires_approval).toBe(false);
    // v13.25.10: the five high-impact verbs PLUS move/rename/copy/zip park.
    expect(body.tools.filter((t) => t.requires_approval).map((t) => t.verb).sort())
      .toEqual(['copy_file', 'empty_recycle_bin', 'move_file', 'rename_file',
        'send_message', 'shutdown_pc', 'submit_form', 'trash', 'zip_folder']);
    const trash = body.tools.find((t) => t.verb === 'trash');
    expect(trash?.verdict).toBe('CONFIRM');
    expect(trash?.requires_approval).toBe(true);
    expect(body.tools.filter((t) => t.verdict === 'DENY').map((t) => t.verb)).toEqual(['run_shell']);
    const denied = body.tools.find((t) => t.verb === 'run_shell');
    expect(denied?.verdict).toBe('DENY');
    expect(denied?.risk_class).toBe('R5');
    // v13.12: the Computer Use Engine's loop is voice-reachable — four are new
    // declarations, capture_screen reuses take_screenshot's entry.
    expect(body.voice).toContain('analyze_screen');
    expect(body.voice).toContain('find_ui_element');
    expect(body.voice).toContain('click_ui_element');
    expect(body.voice).toContain('verify_action');
    expect(body.voice).toContain('open_folder');
    const shell = body.tools.find((t) => t.verb === 'run_shell');
    expect(shell?.verdict).toBe('DENY');
  });

  it('the legacy SKILLS catalogue is still derived from the same registry (v13.26)', () => {
    // v13.26: GET /skills now proxies the runtime SkillList op (the Dynamic
    // Skill Engine); the static catalogue survives as the exported fallback
    // other surfaces lean on, so its derivation stays pinned here.
    expect(SKILLS.length).toBe(83);
    expect(SKILLS.find((s) => s.name === 'screen_click')?.permission_level).toBe(0);   // v13.14.2: runs instantly, no approval level
    expect(SKILLS.find((s) => s.name === 'set_volume')?.permission_level).toBe(1);     // reversible
    expect(SKILLS.find((s) => s.name === 'get_volume')?.permission_level).toBe(0);     // read-only
    expect(SKILLS.find((s) => s.name === 'run_shell')?.permission_level).toBe(3);      // denied
  });

  it('GET /skills proxies SkillList to the runtime and surfaces its result (v13.26)', async () => {
    const res = await handleApi('GET', '/skills');
    expect(res.status).toBe(200);
    expect(calls.some((c) => c.op === 'SkillList')).toBe(true);
    const pending = await handleApi('GET', '/skills/pending');
    expect(pending.status).toBe(200);
    expect(calls.some((c) => c.op === 'SkillDrafts')).toBe(true);
    const enable = await handleApi('POST', '/skills/enable', JSON.stringify({ id: 'web-research' }));
    expect(enable.status).toBe(200);
    expect(calls.some((c) => c.op === 'SkillEnable' && c.payload.id === 'web-research')).toBe(true);
    // v13.26.1: marketplace / sync / executable-trust routes proxy too
    for (const [path, op, body] of [
      ['/skills/marketplace', 'SkillMarketplace', { url: 'https://m.example/index.json' }],
      ['/skills/marketplace-install', 'SkillMarketplaceInstall', { url: 'https://m.example/p.zip', sha256: 'a'.repeat(64) }],
      ['/skills/sync-export', 'SkillSyncExport', { path: 'C:/sync' }],
      ['/skills/sync-import', 'SkillSyncImport', { path: 'C:/sync' }],
      ['/skills/executable-trust', 'SkillExecutableTrust', { id: 'custom-pdf-tool' }],
      ['/skills/executable-set', 'SkillExecutableSet', { enabled: true }],
    ] as const) {
      calls.length = 0;
      const r = await handleApi('POST', path, JSON.stringify(body));
      expect(r.status).toBe(200);
      expect(calls.some((c) => c.op === op)).toBe(true);
    }
  });
});

describe('device self-test', () => {
  it('runs five real ToolInvoke checks and reports pass and unavailable honestly', async () => {
    selftestFailVerbs = ['list_wifi_networks', 'list_browser_tabs'];
    const res = await handleApi('POST', '/selftest');
    const body = res.body as { results: Array<{ verb: string; ok: boolean; detail: string }>; ok_count: number; unavailable_count: number };
    expect(body.results.length).toBe(5);
    expect(body.ok_count).toBe(3);
    expect(body.unavailable_count).toBe(2);
    const wifi = body.results.find((r) => r.verb === 'list_wifi_networks');
    expect(wifi?.ok).toBe(false);
    expect(wifi?.detail).toContain('unavailable on this device');
    expect(calls.filter((c) => c.op === 'ToolInvoke').length).toBe(5);
    // every check was a real call — nothing simulated
    expect(calls.filter((c) => c.op === 'ToolInvoke').map((c) => c.payload.verb).sort())
      .toEqual(['get_system_status', 'get_volume', 'list_browser_tabs', 'list_wifi_networks', 'system_doctor']);
  });
});

describe('task records', () => {
  it('an unknown task detail is an honest 404, never a fake empty task', async () => {
    const res = await handleApi('GET', '/records/tasks/nope');
    expect(res.status).toBe(404);
    expect((res.body as { error: { code: string } }).error.code).toBe('E_NOT_FOUND');
  });

  it('the task list asks the runtime with a bounded limit', async () => {
    await handleApi('GET', '/records/tasks');
    const call = calls.find((c) => c.op === 'TaskList');
    expect(call?.payload.limit).toBe(20);
  });
});
