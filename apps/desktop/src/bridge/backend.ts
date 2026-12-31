/**
 * The AURA backend behind the UI — every `/api/*` call the verbatim port
 * makes is answered here, over the real runtime where a real answer exists
 * (chat → UserCommand, metrics → get_system_status, keys → keyring commands,
 * memory → MemoryManage with consent) and over the honest local workspace
 * store where the UI keeps records (notes, tasks, reminders, notices).
 */
import type {
  ConfigResponse, HealthCheck, LogEvent, Message, Metrics, SettingValue, Skill,
  Status, VoiceStatus, WorkspaceRecord,
} from '../ui/api';
import { errorHint, tauriTransport, validate, type Transport, type CommandResult, type Op } from '../lib/ipc';
import { detectCommandLanguage } from '../lib/language';
import { runtimeTransport } from '../lib/runtime';
import { createMock } from '../lib/mock';
import { CONFIG_DEFAULTS, CONFIG_SCHEMA } from './schema';
import toolRegistryJson from '../lib/tool-registry.json';
import voiceToolsJson from '../lib/voice-tools.json';
import * as store from './store';
import {
  emit, emitConversation, emitGeneration, emitLog, emitNotification,
  emitVoiceCommand, emitVoiceLevel, emitVoiceState,
} from './events';
import { resolveVoiceApproval } from './voice-approvals';

export interface ApiResponse {
  status: number;
  body: unknown;
  blob?: Blob;
}

let transport: Transport | null = null;
export function setTransport(next: Transport | null): void {
  transport = next;
}
/** Tauri host first; then the dev loopback runtime; then the rule-faithful mock. */
/** v13.21 — the Python-rendered Soul prompt for the voice session setup.
    Best-effort: any failure yields '' (voice then uses its built-in
    instruction alone) — a settings read must never block the microphone. */
export async function soulPromptForVoice(): Promise<string> {
  try {
    const reply = await (await pipe()).call<{ prompt?: unknown }>('SoulGet', {});
    return reply.ok && reply.result && typeof reply.result.prompt === 'string'
      ? reply.result.prompt : '';
  } catch {
    return '';
  }
}

/** v13.25 — the last voice turn's emotion steering (delivery line + tone
    hint) for the Live session setup. Best-effort like the Soul read: ''
    on any failure — voice setup must never wait on feelings. */
export async function emotionPromptForVoice(): Promise<string> {
  try {
    const reply = await (await pipe()).call<{ state?: { hint?: unknown; delivery?: unknown } | null }>('MemoryManage', { action: 'emotion_state', query: 'voice' });
    const st = reply.ok ? reply.result?.state : null;
    if (!st) return '';
    const parts = [st.delivery, st.hint].filter((x): x is string => typeof x === 'string' && x.trim().length > 0);
    return parts.join('\n\n');
  } catch {
    return '';
  }
}

async function pipe(): Promise<Transport> {
  if (transport) return transport;
  transport = tauriTransport() ?? (await runtimeTransport()) ?? createMock();
  return transport;
}

// ── config ──────────────────────────────────────────────────────────────────

function configValues(): Record<string, SettingValue> {
  return { ...CONFIG_DEFAULTS, ...store.readConfig() };
}

let credentialConfigured = false;
let providersConfigured = 0;

async function refreshProviderState(): Promise<void> {
  try {
    const reply = await (await pipe()).call<{ checks?: { providers_configured?: number } }>('HealthProbe', {});
    if (reply.ok && reply.result) {
      providersConfigured = Number(reply.result.checks?.providers_configured ?? 0);
    }
  } catch {
    /* the honest flag stays where it was */
  }
  try {
    const tauri = (globalThis as unknown as { __TAURI__?: { core?: { invoke?: Function } } }).__TAURI__;
    const invoke = tauri?.core?.invoke;
    if (invoke) {
      credentialConfigured = Boolean(await (invoke as Function)('voice_key_status'));
    } else {
      credentialConfigured = providersConfigured > 0;
    }
  } catch {
    credentialConfigured = providersConfigured > 0;
  }
}

function configResponse(): ConfigResponse {
  return {
    schema: { properties: CONFIG_SCHEMA },
    values: configValues(),
    credential_configured: credentialConfigured,
    credential_required: true,
  };
}

// ── status ──────────────────────────────────────────────────────────────────

let activity = 'idle';
const startTime = Date.now();

async function buildStatus(): Promise<Status> {
  await refreshProviderState();
  const metrics: Metrics = {
    // v13.26.19: null until the runtime actually measures — a fabricated
    // 0% once rendered as a real reading on the System Status page.
    cpu_percent: null, memory_percent: null, memory_used_gb: null, memory_total_gb: null,
    disk_percent: null, uptime_seconds: Math.floor((Date.now() - startTime) / 1000),
    platform: navigator.platform || 'windows', cpu_count: navigator.hardwareConcurrency || 4,
    battery_percent: null,
    agent_rss_mb: null, python_version: null, disk_free_gb: null, disk_total_gb: null,
    net_sent_mb: null, net_recv_mb: null,
  };
  let checks: HealthCheck[] = [];
  let health = 'ready';
  try {
    const reply = await (await pipe()).call<{ verb: string; ok: boolean; data: Record<string, unknown> }>('ToolInvoke', {
      verb: 'get_system_status', args: {},
    });
    if (reply.ok && reply.result?.data) {
      const d = reply.result.data;
      const num = (k: string, fallback = 0) => Number(d[k] ?? fallback);
      const numOrNull = (k: string): number | null =>
        (typeof d[k] === 'number' && Number.isFinite(d[k] as number) ? (d[k] as number) : null);
      // v13.26.19: the Windows backend reports ram_percent + byte counts —
      // read those keys (the old code read absent keys and showed fake 0s).
      metrics.cpu_percent = numOrNull('cpu_percent');
      metrics.memory_percent = numOrNull('memory_percent') ?? numOrNull('ram_percent');
      const memUsedBytes = numOrNull('memory_used_bytes');
      const memTotalBytes = numOrNull('memory_total_bytes');
      metrics.memory_used_gb = numOrNull('memory_used_gb')
        ?? (memUsedBytes != null ? Math.round((memUsedBytes / 1e9) * 10) / 10 : null);
      metrics.memory_total_gb = numOrNull('memory_total_gb')
        ?? (memTotalBytes != null ? Math.round((memTotalBytes / 1e9) * 10) / 10 : null);
      metrics.disk_percent = numOrNull('disk_percent');
      const sentBytes = numOrNull('net_sent_bytes');
      const recvBytes = numOrNull('net_recv_bytes');
      metrics.net_sent_mb = sentBytes != null ? Math.round((sentBytes / 1e6) * 10) / 10 : null;
      metrics.net_recv_mb = recvBytes != null ? Math.round((recvBytes / 1e6) * 10) / 10 : null;
      if (d.uptime_seconds !== undefined) metrics.uptime_seconds = num('uptime_seconds');
      if (d.battery_percent !== undefined && d.battery_percent !== null) metrics.battery_percent = num('battery_percent');
      if (typeof d.process_rss_mb === 'number') metrics.agent_rss_mb = d.process_rss_mb;
      if (typeof d.python_version === 'string') metrics.python_version = d.python_version;
      if (typeof d.disk_free_bytes === 'number') metrics.disk_free_gb = Math.round((d.disk_free_bytes / 1e9) * 10) / 10;
      if (typeof d.disk_total_bytes === 'number') metrics.disk_total_gb = Math.round((d.disk_total_bytes / 1e9) * 10) / 10;
    } else {
      // v13.25.10: a refused/failed reply is degraded too — metrics stay at
      // their no-reading defaults and the status page shows unavailable,
      // never a healthy-looking fake 0% dashboard.
      health = 'degraded';
    }
  } catch {
    health = 'degraded';
  }
  const llm: HealthCheck = {
    id: 'llm', name: 'Intelligence provider',
    status: credentialConfigured || providersConfigured > 0 ? 'ready' : 'unconfigured',
    detail: credentialConfigured || providersConfigured > 0
      ? 'A provider key is configured for this device.'
      : 'No provider key yet — add one in Configuration → AI & Providers.',
  };
  // v13.26.39: the Memory check now follows the REAL stats probe instead of
  // a hardcoded 'ready' (the probe already ran below for the count, but its
  // failure never reached the check). No answer → 'degraded', count null.
  let memoryTotal: number | null = null;
  try {
    const mr = await (await pipe()).call<{ stats?: { total?: number } }>('MemoryManage', { action: 'stats' });
    if (mr.ok && typeof mr.result?.stats?.total === 'number') memoryTotal = mr.result.stats.total;
  } catch { /* honest null — partial failure must not blank other diagnostics */ }
  const memoryCheck: HealthCheck = {
    id: 'memory', name: 'Memory',
    status: memoryTotal != null ? 'ready' : 'degraded',
    detail: memoryTotal != null
      ? `Vault-sealed local memory is available (${memoryTotal} record${memoryTotal === 1 ? '' : 's'}).`
      : 'Memory service did not answer — saved memories may be unavailable.',
  };
  // Same honesty for tools: ready only when the live get_system_status
  // probe above actually answered (health var), never by assertion.
  const toolCheck: HealthCheck = {
    id: 'tools', name: 'Computer tools',
    status: health === 'ready' ? 'ready' : 'degraded',
    detail: health === 'ready'
      ? 'Policy-gated tool runtime answered a live status probe.'
      : 'Tool runtime status probe failed — computer tools may be unavailable.',
  };
  checks = [llm, memoryCheck, toolCheck];
  return {
    version: '13.26.45', health,
    activity,
    metrics,
    checks,
    counts: {
      notes: store.listRecords('notes').length,
      tasks: store.listRecords('tasks').length,
      memory: memoryTotal,
    },
  };
}

// ── helpers ─────────────────────────────────────────────────────────────────

function nowIso(): string {
  return new Date().toISOString();
}

function fail(status: number, detail: string): ApiResponse {
  return { status, body: { detail } };
}

function log(subsystem: string, level: string, message: string): void {
  const entry: LogEvent = { id: store.uid(), time: nowIso(), subsystem, level, message };
  rememberLog(entry);
  emitLog(entry);
}

/** v13.26.15 — what the PC-control overlay shows for one executed verb: a
 * plain label ("Clicking: OK") plus the click point when the verb reports
 * one. Coordinates ride along only when the runtime measured them. */
const PC_ACTION_LABELS: Record<string, string> = {
  screen_click: 'Clicking', click_ui_element: 'Clicking', click_element: 'Clicking',
  screen_type: 'Typing', set_value: 'Typing', browser_key: 'Pressing keys',
  open_app: 'Opening', open_url: 'Opening', open_folder: 'Opening folder',
  open_windows_settings: 'Opening Settings', play_youtube: 'Opening YouTube',
  take_screenshot: 'Looking at the screen', capture_screen: 'Looking at the screen',
  capture_window: 'Looking at the window', analyze_screen: 'Reading the screen',
  explain_screenshot: 'Looking at the screen', find_ui_element: 'Finding on screen',
  verify_action: 'Verifying',
};

export function pcActionPayload(verb: string, data: unknown): { verb: string; label: string; x: number | null; y: number | null } {
  const d = (data ?? {}) as Record<string, unknown>;
  const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const named = typeof d.label === 'string' && d.label ? d.label : typeof d.target === 'string' ? d.target : '';
  const label = (PC_ACTION_LABELS[verb] ?? verb.replace(/_/g, ' ')) + (named ? `: ${named.slice(0, 60)}` : '');
  return { verb, label, x: num(d.x), y: num(d.y) };
}

/** Fan one executed verb out to the shim → transparent PC overlay window.
 * Purely visual (activity pill + click marker); never throws into a turn. */
export function emitPcAction(verb: string, data: unknown): void {
  try { emit('events', { type: 'pc.action', payload: pcActionPayload(verb, data) }); } catch { /* visuals never break a turn */ }
}

/** The same shape HomeChat composes: message + code block + 💡 hint. */
export function formatReply(result: CommandResult): string {
  const parts: string[] = [];
  // v13.15: set_reminder surfaces here — the runtime attaches due texts to the
  // result of the user's next interaction (each delivered exactly once).
  const dueReminders = ((result as unknown as { due_reminders?: string[] }).due_reminders ?? [])
    .filter((t) => typeof t === 'string' && t.trim());
  if (result.error) {
    const hint = errorHint(result.error.code);
    parts.push(result.error.message || result.error.code);
    if (hint) parts.push(`💡 ${hint}`);
    for (const t of dueReminders) parts.push(`⏰ ${t}`);
    return parts.join('\n');
  }
  const rows = result.results;
  const evidence = result.evidence ?? (rows?.length ? rows[rows.length - 1] : undefined);
  for (const t of dueReminders) parts.push(`⏰ ${t}`);
  if (result.plan?.question) parts.push(result.plan.question);
  if (evidence) {
    const d = (evidence.data ?? {}) as Record<string, unknown>;
    // v13.8 — a played song must SAY what is playing, confirm it, and show the
    // numbered list (the standing requirement "named song must play then
    // confirm"; the ordinal follow-up "first/second/third song" needs the list
    // on screen too). The old code fell through to a bare "play_youtube → done".
    // P0.1 — honest foreground words: a started process is NOT a visible
    // window. When the activation verdict rode along, say what really
    // happened (brought to front, or opened-but-behind) instead of a bare
    // "done" that implies the user can see it.
    const act = (d.activation && typeof d.activation === 'object')
      ? d.activation as Record<string, unknown> : undefined;
    const actLine = !act ? '' : act.success
      ? `🪟 Brought to the front${act.activated_title ? `: ${String(act.activated_title)}` : ''}`
      : `🪟 Opened, but Windows kept it behind other windows — please switch to it${act.activated_title ? ` (${String(act.activated_title)})` : ''}.`;
    if (evidence.verb === 'play_youtube' && (d.url || d.title)) {
      const title = String(d.title || '');
      const url = String(d.url || '');
      parts.push(title ? `▶ Playing: ${title}` : `▶ Playing: ${url}`);
      if (d.playing_confirmed && d.playing_tab_title) {
        parts.push(`Confirmed in AURA's browser: ${String(d.playing_tab_title)}`);
      } else if (d.playback_note) {
        parts.push(String(d.playback_note));
      }
      if (actLine) parts.push(actLine);
      const found = Array.isArray(d.results) ? d.results as Array<Record<string, unknown>> : [];
      if (found.length) {
        const lines = found.map((r) => `${String(r.index ?? '')}. ${String(r.title || r.url || '')}`).join('\n');
        parts.push(`Songs found — say "first song" / "second song" / "third song" to pick one:\n${lines}`);
      }
      if (d.error_note) parts.push(String(d.error_note));
      return parts.join('\n\n');
    }
    // v13.15 — the "add all 14" verbs say something human instead of "verb → done".
    const v15 = (line: string): string => {
      parts.push(line);
      if (actLine) parts.push(actLine);
      return parts.join('\n\n');
    };
    switch (evidence.verb) {
      case 'calculate':
        return v15(`🧮 ${String(d.expression ?? '')} = ${String(d.result ?? '')}`);
      case 'lock_pc':
        return v15(d.locked ? '🔒 PC locked.' : '🔒 Lock requested — Windows did not confirm it.');
      case 'set_reminder':
        return v15(`⏰ Reminder set for ${String(d.due_at ?? '')}: ${String(d.text ?? '')}`);
      case 'list_windows': {
        const wins = Array.isArray(d.windows) ? d.windows as Array<Record<string, unknown>> : [];
        const lines = wins.map((w) => `• ${String(w.title || '(no title)')}`).join('\n');
        return v15(`🪟 ${String(d.count ?? wins.length)} open window(s):\n${lines || '(none)'}`);
      }
      case 'search_files': {
        const ms = Array.isArray(d.matches) ? d.matches as Array<Record<string, unknown>> : [];
        const lines = ms.map((m) => `• ${String(m.path || '')}`).join('\n');
        return v15(ms.length ? `🔎 Found:\n${lines}` : '🔎 Nothing matched that name.');
      }
      case 'set_clipboard':
        return v15(`📋 Copied ${String(d.characters ?? '')} character(s) to the clipboard.`);
      case 'search_browser':
        return v15(`🔎 Searching: ${String(d.url ?? '')}`);
      case 'browser_key':
        return v15(`🌐 ${String(d.action ?? '')} sent to ${String(d.window ?? 'the browser window')}.`);
      case 'play_media':
        return v15(`▶ Playing: ${String(d.path ?? '')}`);
      case 'read_document':
        return v15(`📄 ${String(d.format ?? 'Document')}${d.truncated ? ' (first part):' : ':'}\n${String(d.text ?? '').slice(0, 4000)}`);
    }
    const text = String(d.message ?? d.text ?? d.description ?? d.answer ?? '');
    const code = String(d.code ?? d.command ?? d.path ?? '');
    if (text) parts.push(text);
    if (code) parts.push(code);
    if (actLine) parts.push(actLine);
    if (!text && !code && !actLine) parts.push(`${evidence.verb} → ${evidence.ok ? 'done' : 'failed'}`);
  }
  if (result.research?.answer) parts.push(result.research.answer);
  // v13.25.3: five high-impact verbs (trash, send_message, submit_form,
  // empty_recycle_bin, shutdown_pc) park on approvals — the banner below
  // surfaces each one; the reply text here stays arrival-only (the parked
  // action has NOT run yet, so formatReply must not claim it did).
  if (!parts.length) {
    parts.push(result.state === 'completed' ? '✅ Done.' : `Task ${result.state}.`);
  }
  return parts.join('\n\n');
}

// ── chat ────────────────────────────────────────────────────────────────────

const cancelled = new Set<string>();

/** Approvals the runtime is waiting on, keyed by approval_id. The Allow/Deny
 *  banner in the UI confirms through POST /tasks/:id/confirm, which resolves
 *  here — one yes runs exactly the payload that was shown. */
const pendingApprovals = new Map<string, { session: string; question: string; detail?: string | null }>();

const pctOrUnavail = (v: number | null): string => (v == null ? 'unavailable' : `${v}%`);

async function chat(content: string, session: string): Promise<ApiResponse> {
  if (content.trim() === '/status') {
    const status = await buildStatus();
    const lines = [
      `CPU ${pctOrUnavail(status.metrics.cpu_percent)} · Memory ${pctOrUnavail(status.metrics.memory_percent)} · Disk ${pctOrUnavail(status.metrics.disk_percent)} used`,
      `Provider: ${status.checks[0]?.detail ?? ''}`,
      `Notes ${status.counts.notes} · Tasks ${status.counts.tasks}`,
    ];
    return messageResponse(session, 'user', content, lines.join('\n'));
  }
  activity = 'thinking';
  emitGeneration('start', session);
  // The contract (ipc.ts validate) pairs memory_ids with use_memory_context:
  // only explicitly saved memories may ride along, as an explicit 1–3-ID list.
  // Never send the flag alone — that is exactly the 'explicit per-request
  // consent' error the first build shipped with.
  // `lang` must be exactly 'bn' or 'en' (contracts/ipc.schema.json enum) — the
  // old literal 'auto' made the runtime reject EVERY chat turn with
  // E_SCHEMA_INVALID ("not one of"), which is the field bug "chat never answers".
  const payload: Record<string, unknown> = { text: content, lang: detectCommandLanguage(content), session_id: session };
  if (configValues().memory_enabled === false) {
    payload.use_memory_context = false;
  } else {
    try {
      const found = await (await pipe()).call<{ items?: Array<{ id: string }> }>('MemoryManage', {
        action: 'search', query: content.slice(0, 200),
      });
      const ids = (found.ok ? (found.result?.items ?? []) : [])
        .map((item) => item.id).filter((id) => typeof id === 'string' && id).slice(0, 3);
      if (ids.length) {
        payload.use_memory_context = true;
        payload.memory_ids = ids;
      }
    } catch {
      /* memory search is best-effort; the turn must still run */
    }
  }
  if (validate('UserCommand', payload)) {
    delete payload.use_memory_context;
    delete payload.memory_ids;
  }
  const reply = await (await pipe()).call<CommandResult>('UserCommand', payload);
  activity = 'idle';
  if (!reply.ok || !reply.result) {
    const code = reply.error?.code ?? 'E_TOOL_FAILED';
    const hint = errorHint(code);
    const text = [reply.error?.message || code, hint ? `💡 ${hint}` : ''].filter(Boolean).join('\n');
    emitGeneration('end', session);
    return messageResponse(session, 'user', content, text);
  }
  const answer = formatReply(reply.result);
  emitGeneration('delta', session, answer);
  emitGeneration('end', session);
  // The policy engine parked this turn on explicit approvals. Surface each one
  // through the confirmation banner — with the exact arguments, never hidden —
  // so a real Allow/Deny decision can reach ConfirmResult.
  // v13.26.15 — PC-control overlay feed: each executed verb becomes a
  // pc.action (pill text + click marker in the overlay window).
  for (const row of reply.result.results ?? []) { if (row.ok) emitPcAction(row.verb, row.data); }
  for (const ap of reply.result.approvals ?? []) {
    const argsText = JSON.stringify(ap.args ?? {});
    const question = `AURA wants to run ${ap.verb} with ${argsText} (risk ${ap.risk_class}). Allow or deny?`;
    pendingApprovals.set(ap.approval_id, { session, question, detail: ap.detail ?? null });
    emit('events', { type: 'task.confirmation', payload: { task_id: ap.approval_id, question, detail: ap.detail ?? null } });
    log('policy', 'warn', `Approval required: ${ap.verb} ${argsText}`);
  }
  return messageResponse(session, 'user', content, answer);
}

function messageResponse(session: string, role: string, userText: string, answer: string): ApiResponse {
  const user: Message = { id: store.uid(), session_id: session, role, content: userText, created_at: nowIso() };
  const assistant: Message = { id: store.uid(), session_id: session, role: 'assistant', content: answer, created_at: nowIso() };
  const existing = store.listMessages(session);
  store.saveMessages(session, [...existing, user, assistant]);
  // Defer the stream frame past the POST response: the reference App appends the
  // returned message itself and then lets the refetch replace the list —
  // emitting synchronously here would race the two into a duplicate bubble.
  setTimeout(() => emitConversation(), 25);
  fireTaskTriggers();
  return { status: 200, body: assistant };
}

function quietNow(): boolean {
  // The UI copy promises: notices respect Proactive setting, quiet hours and
  // gaming mode. Reminders bypass this (they are user-scheduled).
  const values = configValues();
  if (values.proactive_enabled !== true || values.gaming_mode === true) return true;
  const hour = new Date().getHours();
  const start = Number(values.quiet_start ?? 22);
  const end = Number(values.quiet_end ?? 8);
  return start === end ? false : (start > end ? hour >= start || hour < end : hour >= start && hour < end);
}

function fireTaskTriggers(): void {
  if (quietNow()) return;
  for (const rule of store.listTriggers()) {
    if (!rule.enabled || rule.kind !== 'task_completed') continue;
    const last = rule.last_fired ? Date.parse(rule.last_fired) : 0;
    if (Date.now() - last < rule.cooldown_seconds * 1000) continue;
    store.updateTrigger(rule.id, { last_fired: nowIso() });
    const notice = store.addNotice(rule.name, 'A task completed.', 'triggers');
    emitNotification({ title: notice.title, body: notice.body });
  }
}

// ── voice: AURA's real Gemini Live engine (bridge/VoiceEngine.tsx drives the
//      socket). This side owns the honest gates — cloud-voice consent and the
//      keyring key — plus the status stream the VoiceControl renders. ──

interface VoiceRuntime {
  running: boolean;
  muted: boolean;
  session: string;
  detail: string;
}
const voice: VoiceRuntime = { running: false, muted: false, session: 'main', detail: 'Voice is off.' };

function voiceStatus(state = voice.running ? (voice.muted ? 'muted' : 'listening') : 'off'): VoiceStatus {
  const values = configValues();
  return {
    state,
    detail: voice.detail,
    running: voice.running,
    muted: voice.muted,
    session_id: voice.session,
    push_to_talk: String(values.voice_push_to_talk ?? 'off'),
    push_to_talk_held: false,
    push_to_talk_global: false,
    barge_in: String(values.voice_barge_in ?? 'off'),
    barge_in_active: false,
    consent: Boolean(values.voice_cloud_consent),
    credential_configured: credentialConfigured,
    model: String(values.voice_live_model ?? ''),
    input_device: String(values.voice_input_device ?? '') || null,
    output_device: String(values.voice_output_device ?? '') || null,
    echo: null,
  };
}

function setVoiceState(state: string): void {
  emitVoiceState(voiceStatus(state) as unknown as Record<string, unknown>);
}

/** The engine reports live-session facts back here; the stream feeds VoiceControl. */
export function reportVoiceState(patch: Partial<VoiceRuntime> & { state?: string }): void {
  if (patch.running !== undefined) voice.running = patch.running;
  if (patch.muted !== undefined) voice.muted = patch.muted;
  if (patch.detail !== undefined) voice.detail = patch.detail;
  if (patch.session !== undefined) voice.session = patch.session;
  setVoiceState(patch.state ?? (voice.running ? (voice.muted ? 'muted' : 'listening') : 'off'));
}

// ── the router ──────────────────────────────────────────────────────────────

export async function handleApi(method: string, path: string, rawBody?: unknown, headers?: Record<string, string>): Promise<ApiResponse> {
  const body = (typeof rawBody === 'string' ? safeJson(rawBody) : rawBody) ?? {};
  const m = method.toUpperCase();

  if (path === '/status' && m === 'GET') {
    return { status: 200, body: await buildStatus() };
  }

  if (path === '/config' && m === 'GET') {
    await refreshProviderState();
    return { status: 200, body: configResponse() };
  }
  if (path === '/config' && m === 'PATCH') {
    const patch = body as Record<string, SettingValue>;
    for (const key of Object.keys(patch)) {
      if (!(key in CONFIG_SCHEMA)) return fail(422, `Unsupported setting: ${key}`);
    }
    store.writeConfig({ ...store.readConfig(), ...patch });
    log('settings', 'info', `Configuration updated (${Object.keys(patch).join(', ') || 'no changes'}).`);
    return { status: 200, body: configValues() };
  }

  if (path === '/provider/test' && m === 'POST') {
    await refreshProviderState();
    const check: HealthCheck = credentialConfigured || providersConfigured > 0
      ? { id: 'llm', name: 'Intelligence provider', status: 'ready', detail: 'The saved connection answered.' }
      : { id: 'llm', name: 'Intelligence provider', status: 'unconfigured', detail: 'No provider key is saved yet.' };
    return { status: 200, body: check };
  }
  if (path === '/provider/credential' && m === 'PUT') {
    const key = String((body as { key?: string }).key ?? '').trim();
    if (!key) return fail(422, 'Enter an API key.');
    const ok = await tauriCommand('save_gemini_api_key', { apiKey: key });
    if (!ok) return fail(500, 'The key could not be saved on this device.');
    await tauriCommand('sidecar_restart', {});
    await refreshProviderState();
    log('provider', 'info', 'Provider key saved to the Windows keyring.');
    return { status: 200, body: { ok: true } };
  }
  if (path === '/provider/credential' && m === 'DELETE') {
    if (headers?.['X-Aura-Confirm'] !== 'delete') return fail(400, 'Confirm the deletion.');
    await tauriCommand('remove_gemini_api_key', {});
    await tauriCommand('sidecar_restart', {});
    await refreshProviderState();
    log('provider', 'info', 'Provider key removed from the Windows keyring.');
    return { status: 200, body: { ok: true } };
  }

  if (path === '/logs' && m === 'GET') {
    return { status: 200, body: recentLogs };
  }

  if (path === '/chat' && m === 'POST') {
    const content = String((body as { content?: string }).content ?? '').trim();
    const session = String((body as { session_id?: string }).session_id ?? 'main');
    if (!content) return fail(422, 'Message text is required.');
    cancelled.delete(session);
    return chat(content, session);
  }
  if (path === '/chat/cancel' && m === 'POST') {
    return { status: 200, body: { ok: true } };
  }
  // v13.12 — MEDIA LINK (STONIC-faithful): the panel's Capture button runs the
  // real take_screenshot verb through the runtime's ScreenPreview op — the
  // image comes back base64-encoded and the file is deleted before the reply
  // (a preview is never kept on disk). Honest codes for the panel's messages:
  // runtime/capture unavailable → NOT_AVAILABLE ("SCREEN OBSERVATION OFF"),
  // anything else → CAPTURE_FAILED.
  if (path === '/v1/computer/screenshot' && m === 'POST') {
    try {
      const reply = await (await pipe()).call<{ image_b64?: string; width?: number; height?: number }>('ScreenPreview', {});
      if (reply.ok && reply.result?.image_b64) {
        return { status: 200, body: { image_b64: reply.result.image_b64, width: reply.result.width ?? null, height: reply.result.height ?? null } };
      }
      const code = reply.error?.code;
      const message = reply.error?.message || 'Screen capture failed.';
      if (code === 'E_RUNTIME_DOWN' || code === 'E_CONFIG_MISSING') {
        return { status: 501, body: { error: { code: 'NOT_AVAILABLE', message, settings_link: 'pc-control' } } };
      }
      return { status: 500, body: { error: { code: 'CAPTURE_FAILED', message, settings_link: 'pc-control' } } };
    } catch (e) {
      const message = e instanceof Error ? e.message : String(e);
      return { status: 501, body: { error: { code: 'NOT_AVAILABLE', message, settings_link: 'pc-control' } } };
    }
  }
  // v13.12 — save-only: persist ONE live voice turn into the same message
  // store `/chat` writes (messageResponse), so history, the sidebar and the
  // model's context see one conversation. No model call: the reply was
  // already spoken by the Live voice — this only records it.
  if (path === '/v1/transcript' && m === 'POST') {
    const role = String((body as { role?: string }).role ?? '');
    const content = String((body as { content?: string }).content ?? '').trim();
    const session = String((body as { conversation_id?: string }).conversation_id
      ?? (body as { session_id?: string }).session_id ?? 'main');
    if ((role !== 'user' && role !== 'assistant') || !content) {
      return fail(422, 'role (user|assistant) and non-empty content are required.');
    }
    const msg: Message = { id: store.uid(), session_id: session, role, content, created_at: nowIso() };
    store.saveMessages(session, [...store.listMessages(session), msg]);
    setTimeout(() => emitConversation(), 25);
    return { status: 200, body: msg };
  }
  const chatMatch = /^\/chat\/([^/]+)$/.exec(path);
  if (chatMatch && m === 'GET') {
    return { status: 200, body: store.listMessages(decodeURIComponent(chatMatch[1] as string)) };
  }

  if (path === '/records/notes') {
    const kind = 'notes';
    if (m === 'GET') return { status: 200, body: store.listRecords(kind) };
    if (m === 'POST') {
      const title = String((body as { title?: string }).title ?? '').trim();
      if (!title) return fail(422, 'A title is required.');
      const record = store.createRecord(kind, title, String((body as { content?: string }).content ?? ''));
      log('records', 'info', `New ${kind.slice(0, -1)} saved on this device.`);
      return { status: 200, body: record };
    }
  }
  const recordMatch = /^\/records\/(notes)\/([^/]+)$/.exec(path);   // task records live in the runtime now
  if (recordMatch) {
    const kind = recordMatch[1] as string;
    const id = recordMatch[2] as string;
    if (m === 'PATCH') {
      const updated = store.updateRecord(kind, id, body as Partial<WorkspaceRecord>);
      return updated ? { status: 200, body: updated } : fail(404, 'Record not found.');
    }
    if (m === 'DELETE') {
      if (headers?.['X-Aura-Confirm'] !== 'delete') return fail(400, 'Confirm the deletion.');
      return store.deleteRecord(kind, id) ? { status: 200, body: { ok: true } } : fail(404, 'Record not found.');
    }
  }

  // memory records run through the runtime's consent gate — never local storage
  // v13.23 — the Gen-1 Memory page is wired to this same runtime store (Soul-style):
  // list/search take an explicit limit, writes accept full text + kind, and a down
  // runtime fails loudly instead of posing as an empty memory.
  const MEM_KINDS = ['fact', 'preference', 'project', 'other'];
  const memKind = (v: unknown): string => {
    const k = String(v ?? '').trim().toLowerCase();
    return MEM_KINDS.includes(k) ? k : 'fact';
  };
  if (path === '/records/memory' && m === 'GET') {
    const limit = Number((body as { limit?: unknown }).limit ?? 0);
    const reply = await (await pipe()).call<{ items?: Array<{ id: string; kind: string; text: string; created_at: number; provenance: string; confidence?: number }> }>('MemoryManage', { action: 'list', ...(limit > 0 ? { limit } : {}) });
    if (!reply.ok) return fail(503, reply.error?.message || 'The memory store could not be read right now.');
    const items = reply.result?.items ?? [];
    return { status: 200, body: items.map(memoryToRecord) };
  }
  if (path === '/records/memory/search' && m === 'POST') {
    const query = String((body as { query?: string }).query ?? '').trim();
    if (!query) return { status: 200, body: [] };
    const limit = Number((body as { limit?: unknown }).limit ?? 40);
    const reply = await (await pipe()).call<{ items?: Array<{ id: string; kind: string; text: string; created_at: number; provenance: string; confidence?: number }> }>('MemoryManage', { action: 'search', query, limit });
    if (!reply.ok) return fail(503, reply.error?.message || 'Memory search is unavailable right now.');
    const items = reply.result?.items ?? [];
    return { status: 200, body: items.map(memoryToRecord) };
  }
  // v13.24 — vector stats + honest reindex (backfill), the automatic-memory
  // prefs mirror, and the voice extraction hook. All runtime-gated inside.
  if (path === '/records/memory/stats' && m === 'POST') {
    const reply = await (await pipe()).call<{ stats?: { enabled: boolean; model: string | null; indexed: number; total: number } }>('MemoryManage', { action: 'stats' });
    if (!reply.ok) return fail(reply.error?.code === 'E_RUNTIME_DOWN' ? 503 : 502, reply.error?.message || 'Memory stats are unavailable right now.');
    return { status: 200, body: reply.result?.stats ?? { enabled: false, model: null, indexed: 0, total: 0 } };
  }
  if (path === '/records/memory/reindex' && m === 'POST') {
    const reply = await (await pipe()).call<{ stats?: { enabled: boolean; model: string | null; indexed: number; total: number; backfilled: number; mode: string } }>('MemoryManage', { action: 'reindex' });
    if (!reply.ok) return fail(reply.error?.code === 'E_RUNTIME_DOWN' ? 503 : 502, reply.error?.message || 'Reindexing is unavailable right now.');
    return { status: 200, body: reply.result?.stats ?? { enabled: false, model: null, indexed: 0, total: 0, backfilled: 0, mode: 'lexical' } };
  }
  if (path === '/records/memory/prefs' && m === 'POST') {
    const payload: Record<string, unknown> = { action: 'prefs' };
    if (typeof (body as { automatic?: unknown }).automatic === 'boolean') payload.automatic = (body as { automatic: boolean }).automatic;
    if (Array.isArray((body as { categories?: unknown }).categories)) {
      payload.categories = ((body as { categories: unknown[] }).categories).filter((c) => typeof c === 'string');
    }
    if (typeof (body as { retention_days?: unknown }).retention_days === 'number') payload.retention_days = (body as { retention_days: number }).retention_days;
    const reply = await (await pipe()).call<{ prefs?: unknown }>('MemoryManage', payload);
    if (!reply.ok) return fail(reply.error?.code === 'E_RUNTIME_DOWN' ? 503 : 422, reply.error?.message || 'Memory preferences could not be saved.');
    return { status: 200, body: reply.result?.prefs ?? {} };
  }
  // v13.26.15 — Settings → PC control mirror. Rides MemoryManage like the
  // memory/emotion prefs (no new IPC op); the executor gate reads these
  // per call, so the page's toggles are the runtime's truth within a save.
  if (path === '/records/pc/prefs' && m === 'POST') {
    const payload: Record<string, unknown> = { action: 'pc_prefs' };
    if (typeof (body as { enabled?: unknown }).enabled === 'boolean') payload.enabled = (body as { enabled: boolean }).enabled;
    if (typeof (body as { screen_observation?: unknown }).screen_observation === 'boolean') payload.screen_observation = (body as { screen_observation: boolean }).screen_observation;
    if (typeof (body as { monitor_index?: unknown }).monitor_index === 'number') payload.monitor_index = (body as { monitor_index: number }).monitor_index;
    const reply = await (await pipe()).call<{ prefs?: unknown }>('MemoryManage', payload);
    if (!reply.ok) return fail(reply.error?.code === 'E_RUNTIME_DOWN' ? 503 : 422, reply.error?.message || 'PC control preferences could not be saved.');
    return { status: 200, body: reply.result?.prefs ?? {} };
  }
  // v13.26.16 — Settings → Agent limits mirror (Bridge limiter + replan
  // budget read these per call; clamped again in the runtime sanitizer).
  if (path === '/records/agent/prefs' && m === 'POST') {
    const payload: Record<string, unknown> = { action: 'agent_prefs' };
    for (const k of ['max_concurrent_tasks', 'max_concurrent_subagents', 'max_replans']) {
      if (typeof (body as Record<string, unknown>)[k] === 'number') payload[k] = (body as Record<string, number>)[k];
    }
    const reply = await (await pipe()).call<{ prefs?: unknown }>('MemoryManage', payload);
    if (!reply.ok) return fail(reply.error?.code === 'E_RUNTIME_DOWN' ? 503 : 422, reply.error?.message || 'Agent limit preferences could not be saved.');
    return { status: 200, body: reply.result?.prefs ?? {} };
  }
  if (path === '/records/memory/extract' && m === 'POST') {
    const text = String((body as { text?: string }).text ?? '').trim();
    if (!text) return fail(422, 'Nothing to extract.');
    const reply = await (await pipe()).call<{ scheduled?: boolean }>('MemoryManage', { action: 'extract', text });
    if (!reply.ok) return fail(reply.error?.code === 'E_RUNTIME_DOWN' ? 503 : 422, reply.error?.message || 'Automatic memory is unavailable right now.');
    return { status: 200, body: { scheduled: true } };
  }
  // v13.25 — Emotion & Empathy surface: the Settings toggle mirror, the
  // voice-session steering read, and the final-transcript voice hook. All
  // ride MemoryManage (still 14 IPC ops); the runtime toggle gates analysis.
  if (path === '/records/emotion/prefs' && m === 'POST') {
    const payload: Record<string, unknown> = { action: 'emotion_prefs' };
    if (typeof (body as { enabled?: unknown }).enabled === 'boolean') payload.automatic = (body as { enabled: boolean }).enabled;
    const reply = await (await pipe()).call<{ prefs?: unknown }>('MemoryManage', payload);
    if (!reply.ok) return fail(reply.error?.code === 'E_RUNTIME_DOWN' ? 503 : 422, reply.error?.message || 'Emotion preferences could not be loaded.');
    return { status: 200, body: reply.result?.prefs ?? {} };
  }
  if (path === '/records/emotion/state' && m === 'POST') {
    const reply = await (await pipe()).call<{ state?: unknown }>('MemoryManage', { action: 'emotion_state', query: String((body as { query?: unknown }).query ?? 'voice') });
    if (!reply.ok) return fail(reply.error?.code === 'E_RUNTIME_DOWN' ? 503 : 502, reply.error?.message || 'Emotion state is unavailable right now.');
    return { status: 200, body: { state: reply.result?.state ?? null } };
  }
  if (path === '/records/emotion/voice' && m === 'POST') {
    const text = String((body as { text?: string }).text ?? '').trim();
    if (!text) return fail(422, 'Nothing to analyze.');
    const payload: Record<string, unknown> = { action: 'emotion_voice', text };
    // v13.25.11: measured features + correlation meta (validated passthrough —
    // numbers must be finite, the status a short string, ids plain integers).
    for (const k of ['energy', 'variation', 'rate', 'peak', 'silence_s'] as const) {
      const v = (body as Record<string, unknown>)[k];
      if (typeof v === 'number' && Number.isFinite(v)) payload[k] = v;
    }
    const cs = (body as Record<string, unknown>).correlation_status;
    if (typeof cs === 'string' && cs.length <= 48) payload.correlation_status = cs;
    for (const k of ['utterance_id', 'audio_segment_id', 'transcript_event_id', 'turn_id'] as const) {
      const v = (body as Record<string, unknown>)[k];
      if (typeof v === 'number' && Number.isFinite(v)) payload[k] = Math.trunc(v);
    }
    const reply = await (await pipe()).call<{ state?: unknown }>('MemoryManage', payload);
    if (!reply.ok) return fail(reply.error?.code === 'E_RUNTIME_DOWN' ? 503 : 422, reply.error?.message || 'Voice emotion analysis is unavailable right now.');
    return { status: 200, body: { state: reply.result?.state ?? null } };
  }
  if (path === '/records/memory' && m === 'POST') {
    const confirm = Boolean((body as { confirm_memory?: boolean }).confirm_memory);
    if (!confirm) return fail(422, 'Memory needs your explicit confirmation before it is stored.');
    const direct = String((body as { text?: string }).text ?? '').trim();
    const text = direct || `${String((body as { title?: string }).title ?? '').trim()}\n${String((body as { content?: string }).content ?? '')}`.trim();
    const reply = await (await pipe()).call<{ memory_id?: string }>('MemoryManage', {
      action: 'remember', text, kind: memKind((body as { kind?: unknown }).kind), consent: true,
    });
    if (!reply.ok) return fail(reply.error?.code === 'E_RUNTIME_DOWN' ? 503 : 422, reply.error?.message || 'This memory could not be saved.');
    log('memory', 'info', 'A memory was saved with your confirmation.');
    return { status: 200, body: { id: reply.result?.memory_id ?? '', ok: true } };
  }
  const memoryMatch = /^\/records\/memory\/([^/]+)$/.exec(path);
  if (memoryMatch && m === 'DELETE') {
    if (headers?.['X-Aura-Confirm'] !== 'delete') return fail(400, 'Confirm the deletion.');
    const reply = await (await pipe()).call<{ forgotten?: boolean }>('MemoryManage', { action: 'forget', memory_id: memoryMatch[1] as string, consent: true });
    if (!reply.ok && reply.error?.code === 'E_RUNTIME_DOWN') return fail(503, reply.error?.message || 'The memory store is unavailable right now.');
    return reply.ok ? { status: 200, body: { forgotten: true } } : fail(404, 'Memory not found.');
  }
  if (memoryMatch && m === 'PATCH') {
    const confirm = Boolean((body as { confirm_memory?: boolean }).confirm_memory);
    if (!confirm) return fail(422, 'Memory changes need your explicit confirmation.');
    const direct = String((body as { text?: string }).text ?? '').trim();
    const text = direct || `${String((body as { title?: string }).title ?? '').trim()}\n${String((body as { content?: string }).content ?? '')}`.trim();
    const kindIn = (body as { kind?: unknown }).kind;
    const reply = await (await pipe()).call<{ updated?: boolean }>('MemoryManage', {
      action: 'edit', memory_id: memoryMatch[1] as string, text, consent: true,
      ...(typeof kindIn === 'string' && kindIn ? { kind: memKind(kindIn) } : {}),
    });
    if (!reply.ok && reply.error?.code === 'E_RUNTIME_DOWN') return fail(503, reply.error?.message || 'The memory store is unavailable right now.');
    return reply.ok && reply.result?.updated
      ? { status: 200, body: { updated: true } }
      : fail(404, reply.error?.message || 'Memory not found.');
  }

  // v13.0 — the Tasks page reads the runtime's OWN task records, not local notes.
  if (path === '/records/tasks' && m === 'GET') {
    const lim = typeof (body as { limit?: unknown })?.limit === 'number' ? (body as { limit: number }).limit : 20;
    const reply = await (await pipe()).call<{ tasks?: unknown[] }>('TaskList', { limit: lim });
    if (!reply.ok || !reply.result) {
      return { status: 200, body: { tasks: [], error: reply.error?.message || reply.error?.code || 'The task list could not be read.' } };
    }
    return { status: 200, body: { tasks: reply.result.tasks ?? [] } };
  }
  const taskDetailMatch = /^\/records\/tasks\/([^/]+)$/.exec(path);
  if (taskDetailMatch && m === 'GET') {
    const id = decodeURIComponent(taskDetailMatch[1] as string);
    const reply = await (await pipe()).call<{ task?: unknown }>('TaskList', { task_id: id });
    if (!reply.ok || !reply.result?.task) {
      return { status: 404, body: { error: { code: reply.error?.code || 'E_NOT_FOUND', message: reply.error?.message || 'No task record with that id.' } } };
    }
    return { status: 200, body: { task: reply.result.task } };
  }
  const cancelTaskMatch = /^\/tasks\/([^/]+)\/cancel$/.exec(path);
  if (cancelTaskMatch && m === 'POST') {
    const id = decodeURIComponent(cancelTaskMatch[1] as string);
    const reply = await (await pipe()).call('CancelTask', { task_id: id });
    if (!reply.ok) {
      return { status: 400, body: { error: { code: reply.error?.code || 'E_TOOL_FAILED', message: reply.error?.message || 'The task could not be cancelled.' } } };
    }
    log('tasks', 'warn', `Task ${id} cancelled by the user.`);
    return { status: 200, body: { ok: true } };
  }
  // v13.26.44 — pause/resume are real now (step-boundary semantics in the
  // runtime: the in-flight step finishes, then the worker waits).
  const pauseTaskMatch = /^\/tasks\/([^/]+)\/pause$/.exec(path);
  const resumeTaskMatch = /^\/tasks\/([^/]+)\/resume$/.exec(path);
  const pauseResumeMatch = pauseTaskMatch ?? resumeTaskMatch;
  if (pauseResumeMatch && m === 'POST') {
    const id = decodeURIComponent(pauseResumeMatch[1] as string);
    const op = pauseTaskMatch ? 'PauseTask' : 'ResumeTask';
    const reply = await (await pipe()).call(op, { task_id: id });
    if (!reply.ok) {
      return { status: 400, body: { error: { code: reply.error?.code || 'E_TOOL_FAILED', message: reply.error?.message || `The task could not be ${pauseTaskMatch ? 'paused' : 'resumed'}.` } } };
    }
    log('tasks', 'warn', `Task ${id} ${pauseTaskMatch ? 'paused' : 'resumed'} by the user.`);
    return { status: 200, body: { ok: true, state: (reply.result as { state?: string } | undefined)?.state } };
  }
  if (path === '/selftest' && m === 'POST') {
    // v13.0 — the device self-test: real read-only (R0) checks, run on THIS device.
    // Every line reports what actually happened; nothing is simulated.
    const checks: Array<{ verb: string; args: Record<string, unknown> }> = [
      { verb: 'get_system_status', args: {} },
      { verb: 'get_volume', args: {} },
      { verb: 'list_wifi_networks', args: {} },
      { verb: 'list_browser_tabs', args: {} },
      { verb: 'system_doctor', args: {} },
    ];
    const results: Array<{ verb: string; ok: boolean; ms: number; detail: string }> = [];
    for (const check of checks) {
      const started = Date.now();
      try {
        const reply = await (await pipe()).call<{ ok?: boolean; data?: Record<string, unknown>; error?: { message?: string; code?: string } }>('ToolInvoke', { verb: check.verb, args: check.args });
        const ms = Date.now() - started;
        if (reply.ok && reply.result?.ok) {
          results.push({ verb: check.verb, ok: true, ms, detail: JSON.stringify(reply.result.data ?? {}).slice(0, 160) });
        } else {
          const err = reply.result?.error ?? reply.error;
          results.push({ verb: check.verb, ok: false, ms, detail: String(err?.message || err?.code || 'unavailable on this device').slice(0, 200) });
        }
      } catch (e) {
        results.push({ verb: check.verb, ok: false, ms: Date.now() - started, detail: (e as Error).message.slice(0, 200) });
      }
    }
    const okCount = results.filter((r) => r.ok).length;
    log('diagnostics', 'info', `Device self-test: ${okCount}/${results.length} checks passed.`);
    return { status: 200, body: { ran_at: new Date().toISOString(), results, ok_count: okCount, unavailable_count: results.length - okCount } };
  }
  const confirmMatch = /^\/tasks\/([^/]+)\/confirm$/.exec(path);
  if (confirmMatch && m === 'POST') {
    const approvalId = decodeURIComponent(confirmMatch[1] as string);
    const approved = Boolean((body as { approved?: boolean }).approved);
    const pending = pendingApprovals.get(approvalId);
    pendingApprovals.delete(approvalId);
    const session = pending?.session ?? 'main';
    const reply = await (await pipe()).call<CommandResult>('ConfirmResult', {
      approval_id: approvalId, decision: approved ? 'approve' : 'deny',
    });
    // v13.11: if a SPOKEN action is what the human just decided, release the
    // awaiting voice toolResponse with this exact reply — the model narrates
    // the real outcome (or the honest denial), never a guess.
    resolveVoiceApproval(approvalId, reply.ok && reply.result
      ? { ok: true, result: reply.result }
      : { ok: false, error: reply.error ?? { code: 'E_APPROVAL_MISMATCH', message: 'approval failed' } });
    if (!reply.ok || !reply.result) {
      const code = reply.error?.code ?? 'E_APPROVAL_MISMATCH';
      const hint = errorHint(code);
      const text = [reply.error?.message || code, hint ? `💡 ${hint}` : ''].filter(Boolean).join('\n');
      emit('events', { type: 'task.failed', payload: { task_id: approvalId } });
      const note = messageResponse(session, 'user', approved ? 'Allow requested action' : 'Deny requested action', text);
      return { status: reply.ok ? 200 : 400, body: note.body };
    }
    const result = reply.result;
    emit('events', { type: result.state === 'completed' ? 'task.completed' : 'task.failed',
      payload: { task_id: approvalId, state: result.state } });
    // A multi-step plan parks on the next card instead of closing — surface it.
    if (result.state === 'awaiting_approval') {
      for (const [nextId, next] of pendingApprovals) {
        emit('events', { type: 'task.confirmation', payload: { task_id: nextId, question: next.question, detail: next.detail ?? null } });
        break;
      }
    }
    const note = messageResponse(session, 'user', approved ? 'Allow requested action' : 'Deny requested action', formatReply(result));
    return { status: 200, body: note.body };
  }
  // v13.26 — Dynamic Skill Engine, wired to the runtime ops. The static
  // SKILLS catalogue above is retired for this route (kept exported as the
  // offline tool-shape fallback other surfaces/tests lean on).
  const skillOp = async (op: Op, payload: Record<string, unknown>) => {
    const reply = await (await pipe()).call<Record<string, unknown>>(op, payload);
    if (!reply.ok || !reply.result) {
      return { status: 502, body: { error: reply.error ?? { code: 'E_RUNTIME_DOWN', message: 'skill engine unavailable' } } };
    }
    return { status: 200, body: reply.result };
  };
  if (path === '/skills' && m === 'GET') return skillOp('SkillList', {});
  if (path === '/skills/pending' && m === 'GET') return skillOp('SkillDrafts', {});
  if (path === '/skills/import' && m === 'POST') return skillOp('SkillImport', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/get' && m === 'POST') return skillOp('SkillGet', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/enable' && m === 'POST') return skillOp('SkillEnable', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/disable' && m === 'POST') return skillOp('SkillDisable', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/configure' && m === 'POST') return skillOp('SkillConfigure', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/delete' && m === 'POST') return skillOp('SkillDelete', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/history' && m === 'POST') return skillOp('SkillHistory', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/draft-approve' && m === 'POST') return skillOp('SkillDraftApprove', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/draft-reject' && m === 'POST') return skillOp('SkillDraftReject', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/execute' && m === 'POST') return skillOp('SkillExecute', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/marketplace' && m === 'POST') return skillOp('SkillMarketplace', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/marketplace-install' && m === 'POST') return skillOp('SkillMarketplaceInstall', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/sync-export' && m === 'POST') return skillOp('SkillSyncExport', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/sync-import' && m === 'POST') return skillOp('SkillSyncImport', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/executable-trust' && m === 'POST') return skillOp('SkillExecutableTrust', (body ?? {}) as Record<string, unknown>);
  if (path === '/skills/executable-set' && m === 'POST') return skillOp('SkillExecutableSet', (body ?? {}) as Record<string, unknown>);

  // MCP Phase 1 — Universal MCP Manager, wired to the runtime ops the same
  // way as skills: flat bridge routes, op call, honest 502 when down.
  const mcpOp = async (op: Op, payload: Record<string, unknown>) => {
    const reply = await (await pipe()).call<Record<string, unknown>>(op, payload);
    if (!reply.ok || !reply.result) {
      return { status: 502, body: { error: reply.error ?? { code: 'E_RUNTIME_DOWN', message: 'mcp manager unavailable' } } };
    }
    return { status: 200, body: reply.result };
  };
  if (path === '/mcp' && m === 'GET') return mcpOp('McpServers', {});
  if (path === '/mcp/add' && m === 'POST') return mcpOp('McpAddServer', (body ?? {}) as Record<string, unknown>);
  if (path === '/mcp/remove' && m === 'POST') return mcpOp('McpRemoveServer', (body ?? {}) as Record<string, unknown>);
  if (path === '/mcp/action' && m === 'POST') return mcpOp('McpServerAction', (body ?? {}) as Record<string, unknown>);
  if (path === '/mcp/configure' && m === 'POST') return mcpOp('McpConfigure', (body ?? {}) as Record<string, unknown>);
  if (path === '/mcp/resource' && m === 'POST') return mcpOp('McpReadResource', (body ?? {}) as Record<string, unknown>);
  if (path === '/registry' && m === 'GET') {
    return { status: 200, body: { tools: toolRegistry, voice: voiceToolNames } };
  }
  // v13.21 — the Soul, finally wired to the runtime store (was shim-local
  // only): GET returns values + defaults + the Python-rendered prompt.
  if (path === '/soul' && m === 'GET') {
    const reply = await (await pipe()).call<Record<string, unknown>>('SoulGet', {});
    if (!reply.ok || !reply.result) {
      return { status: 502, body: { error: reply.error ?? { code: 'E_RUNTIME_DOWN', message: 'soul unavailable' } } };
    }
    return { status: 200, body: reply.result };
  }
  if (path === '/soul' && m === 'PUT') {
    const payload = (body ?? {}) as Record<string, unknown>;
    const picked: Record<string, unknown> = {};
    for (const k of ['name', 'identity', 'style', 'principles']) {
      if (k in payload) picked[k] = payload[k];
    }
    const reply = await (await pipe()).call<Record<string, unknown>>('SoulPut', picked);
    if (!reply.ok || !reply.result) {
      return { status: 422, body: { error: reply.error ?? { code: 'E_SCHEMA_INVALID', message: 'soul rejected' } } };
    }
    return { status: 200, body: reply.result };
  }
  if (path === '/plugins' && m === 'GET') return { status: 200, body: [] };
  if (path === '/agent/skills' && m === 'GET') return { status: 200, body: [] };

  if (path === '/jobs' && m === 'GET') return { status: 200, body: [] };
  if (path === '/agent/goals' && m === 'GET') return { status: 200, body: [] };
  if (path === '/agent/stop' && m === 'POST') return { status: 200, body: { ok: true } };

  if (path === '/voice/status' && m === 'GET') {
    await refreshProviderState();
    return { status: 200, body: voiceStatus() };
  }
  if (path === '/voice/start' && m === 'POST') {
    await refreshProviderState();
    const values = configValues();
    if (values.voice_cloud_consent !== true) {
      voice.detail = 'Allow cloud voice in Configuration → Privacy first.';
      setVoiceState('error');
      return { status: 200, body: voiceStatus('error') };
    }
    if (!credentialConfigured) {
      voice.detail = 'Add a Gemini API key in Configuration → Voice first.';
      setVoiceState('error');
      return { status: 200, body: voiceStatus('error') };
    }
    voice.session = String((body as { session_id?: string }).session_id ?? 'main');
    voice.running = true;
    voice.muted = false;
    voice.detail = 'Connecting to Gemini Live…';
    emitVoiceCommand('start', { session: voice.session });
    setVoiceState('connecting');
    return { status: 200, body: voiceStatus('connecting') };
  }
  if (path === '/voice/stop' && m === 'POST') {
    emitVoiceCommand('stop', {});
    voice.running = false;
    voice.muted = false;
    voice.detail = 'Voice is off.';
    setVoiceState('off');
    emitVoiceLevel(0, 0);
    return { status: 200, body: voiceStatus('off') };
  }
  if (path === '/voice/mute' && m === 'POST') {
    voice.muted = Boolean((body as { muted?: boolean }).muted);
    voice.detail = voice.muted ? 'Microphone muted.' : 'Listening.';
    emitVoiceCommand('mute', { muted: voice.muted });
    setVoiceState(voice.muted ? 'muted' : 'listening');
    return { status: 200, body: voiceStatus(voice.muted ? 'muted' : 'listening') };
  }
  // v13.26.42 AUTH-01/02 — owner speaker verification (on-device ONNX in
  // the runtime). Verify failures map to verdict "unavailable" at HTTP
  // 200 so the voice gate fails CLOSED (drops the utterance) instead of
  // crashing the session; enroll/profile surface the runtime's verdict.
  if (path === '/voice/enroll' && m === 'POST') {
    try {
      const reply = await (await pipe()).call<Record<string, unknown>>('VoiceEnroll', {
        samples: (body as { samples?: unknown })?.samples ?? [],
      });
      if (reply.ok) return { status: 200, body: reply.result ?? {} };
      return { status: 502, body: { error: { code: reply.error?.code ?? 'E_VOICE_ENROLL', message: reply.error?.message ?? 'Enrollment failed.' } } };
    } catch (e) {
      return { status: 502, body: { error: { code: 'NOT_AVAILABLE', message: e instanceof Error ? e.message : String(e) } } };
    }
  }
  if (path === '/voice/verify' && m === 'POST') {
    try {
      const reply = await (await pipe()).call<{ verdict?: string; score?: number | null }>('VoiceVerify', {
        audio: (body as { audio?: unknown })?.audio ?? '',
      });
      if (reply.ok) return { status: 200, body: reply.result ?? { verdict: 'unavailable', score: null } };
      return { status: 200, body: { verdict: 'unavailable', score: null } };
    } catch {
      return { status: 200, body: { verdict: 'unavailable', score: null } };
    }
  }
  if (path === '/voice/profile' && m === 'POST') {
    try {
      const reply = await (await pipe()).call<Record<string, unknown>>('VoiceProfile', {
        action: (body as { action?: unknown })?.action ?? 'status',
      });
      if (reply.ok) return { status: 200, body: reply.result ?? {} };
      return { status: 502, body: { error: { code: reply.error?.code ?? 'E_VOICE_PROFILE', message: reply.error?.message ?? 'Voice profile request failed.' } } };
    } catch (e) {
      return { status: 502, body: { error: { code: 'NOT_AVAILABLE', message: e instanceof Error ? e.message : String(e) } } };
    }
  }
  if (path === '/voice/interrupt' && m === 'POST') {
    emitVoiceCommand('interrupt', {});
    return { status: 200, body: voiceStatus() };
  }
  if (path === '/voice/ptt' && m === 'POST') {
    const held = Boolean((body as { held?: boolean }).held);
    emitVoiceCommand('ptt', { held });
    if (voice.running) {
      voice.muted = !held;
      setVoiceState(held ? 'listening' : 'muted');
    }
    return { status: 200, body: voiceStatus(held ? 'listening' : 'muted') };
  }
  if (path === '/voice/session' && m === 'PUT') {
    voice.session = String((body as { session_id?: string }).session_id ?? 'main');
    return { status: 200, body: voiceStatus() };
  }
  if (path === '/voice/devices' && m === 'GET') {
    // v13.26.44: was a dead stub claiming device picking was unavailable.
    // Enumerate for real (labels need the one-time mic permission, same
    // probe trick as the shim's /v1/audio/devices); Windows-default remains
    // the fallback when nothing readable comes back.
    try {
      const md = navigator.mediaDevices;
      let devices = await md.enumerateDevices();
      const named = (l: MediaDeviceInfo[]) => l.filter((d) => d.deviceId);
      if (!named(devices.filter((d) => d.kind === 'audioinput')).length) {
        try { const probe = await md.getUserMedia({ audio: true }); probe.getTracks().forEach((t) => t.stop()); devices = await md.enumerateDevices(); } catch { /* denied — honest unavailable below */ }
      }
      const pick = (kind: string, base: string) =>
        named(devices.filter((d) => d.kind === kind)).map((d, i) => ({ id: d.deviceId, name: d.label || (i === 0 ? base : `${base} ${i + 1}`) }));
      const input = pick('audioinput', 'Microphone');
      const output = pick('audiooutput', 'Speaker');
      if (!input.length && !output.length) {
        return { status: 200, body: { available: false, input: [], output: [], reason: 'No audio devices could be read — allow microphone access (press START AI once), then try again. The Windows default devices are used meanwhile.' } };
      }
      return { status: 200, body: { available: true, input, output } };
    } catch (e) {
      return { status: 200, body: { available: false, input: [], output: [], reason: `Device list could not be read (${e instanceof Error ? e.message : String(e)}). The Windows default devices are used.` } };
    }
  }
  if (path === '/voice/credential' && m === 'PUT') {
    const key = String((body as { key?: string }).key ?? '').trim();
    if (!key) return fail(422, 'Enter a Gemini API key.');
    const ok = await tauriCommand('save_gemini_api_key', { apiKey: key });
    if (!ok) return fail(500, 'The Gemini key could not be saved on this device.');
    await tauriCommand('sidecar_restart', {});
    await refreshProviderState();
    log('voice', 'info', 'Gemini key saved to the Windows keyring.');
    return { status: 200, body: { ok: true } };
  }
  if (path === '/voice/credential' && m === 'DELETE') {
    if (headers?.['X-Aura-Confirm'] !== 'delete') return fail(400, 'Confirm the deletion.');
    await tauriCommand('remove_gemini_api_key', {});
    await tauriCommand('sidecar_restart', {});
    await refreshProviderState();
    log('voice', 'info', 'Gemini key removed from the Windows keyring.');
    return { status: 200, body: { ok: true } };
  }

  if (path === '/preferences' && m === 'GET') return { status: 200, body: store.listPreferences() };
  if (path === '/preferences' && m === 'POST') {
    const value = String((body as { value?: string }).value ?? '').trim();
    if (!value) return fail(422, 'Preference text is required.');
    return { status: 200, body: store.addPreference(String((body as { category?: string }).category ?? 'communication'), value) };
  }
  const prefMatch = /^\/preferences\/([^/]+)$/.exec(path);
  if (prefMatch && m === 'PATCH') {
    store.updatePreference(prefMatch[1] as string, String((body as { category?: string }).category ?? 'communication'), String((body as { value?: string }).value ?? ''));
    return { status: 200, body: { ok: true } };
  }
  if (prefMatch && m === 'DELETE') {
    if (headers?.['X-Aura-Confirm'] !== 'delete') return fail(400, 'Confirm the deletion.');
    store.deletePreference(prefMatch[1] as string);
    return { status: 200, body: { ok: true } };
  }

  if (path === '/schedules' && m === 'GET') return { status: 200, body: store.listSchedules() };
  if (path === '/schedules' && m === 'POST') {
    const title = String((body as { title?: string }).title ?? '').trim();
    const due = String((body as { due_at?: string }).due_at ?? '');
    if (!title || !due) return fail(422, 'A reminder needs a title and a time.');
    return { status: 200, body: store.addSchedule(title, due, (body as { interval_seconds?: number | null }).interval_seconds ?? null) };
  }
  const schedMatch = /^\/schedules\/([^/]+)\/cancel$/.exec(path);
  if (schedMatch && m === 'POST') {
    store.cancelSchedule(schedMatch[1] as string);
    return { status: 200, body: { ok: true } };
  }

  if (path === '/notifications' && m === 'GET') return { status: 200, body: store.listNotices() };
  const noticeMatch = /^\/notifications\/([^/]+)\/read$/.exec(path);
  if (noticeMatch && m === 'POST') {
    store.markNoticeRead(noticeMatch[1] as string);
    return { status: 200, body: { ok: true } };
  }

  if (path === '/triggers' && m === 'GET') return { status: 200, body: store.listTriggers() };
  if (path === '/triggers' && m === 'POST') {
    const name = String((body as { name?: string }).name ?? '').trim();
    if (!name) return fail(422, 'A rule needs a name.');
    return { status: 200, body: store.addTrigger({
      name,
      kind: String((body as { kind?: string }).kind ?? 'task_completed'),
      target: String((body as { target?: string }).target ?? ''),
      threshold: Number((body as { threshold?: number }).threshold ?? 90),
      cooldown_seconds: Number((body as { cooldown_seconds?: number }).cooldown_seconds ?? 600),
      enabled: Boolean((body as { enabled?: boolean }).enabled ?? true),
    }) };
  }
  const trigMatch = /^\/triggers\/([^/]+)$/.exec(path);
  if (trigMatch && m === 'PATCH') {
    store.updateTrigger(trigMatch[1] as string, body as Partial<store.Trigger>);
    return { status: 200, body: { ok: true } };
  }
  if (trigMatch && m === 'DELETE') {
    if (headers?.['X-Aura-Confirm'] !== 'delete') return fail(400, 'Confirm the deletion.');
    store.deleteTrigger(trigMatch[1] as string);
    return { status: 200, body: { ok: true } };
  }

  if (path === '/research' && m === 'GET') return { status: 200, body: store.listResearch() };
  if (path === '/research' && m === 'POST') {
    const query = String((body as { query?: string }).query ?? '').trim();
    const mode = String((body as { mode?: string }).mode ?? 'quick');
    if (!query) return fail(422, 'A research question is required.');
    activity = 'thinking';
    emitGeneration('start', 'research');
    const reply = await (await pipe()).call<CommandResult>('UserCommand', {
      text: `search the web for: ${query}`, lang: detectCommandLanguage(query), session_id: 'research', use_memory_context: false,
    });
    activity = 'idle';
    emitGeneration('end', 'research');
    if (!reply.ok || !reply.result) {
      return fail(502, reply.error?.message || 'Web research is unavailable right now.');
    }
    const rows = (reply.result.results ?? []).filter((r) => r.ok);
    const sources = rows.slice(0, 8).map((r) => ({
      title: String(r.data.title ?? r.data.name ?? r.verb),
      url: String(r.data.url ?? r.data.link ?? ''),
      snippet: String(r.data.snippet ?? r.data.text ?? r.data.description ?? ''),
    })).filter((s) => s.url);
    const report: store.ResearchReport = {
      id: store.uid(), query, mode, retrieved_at: nowIso(),
      answer: reply.result.research?.answer ?? formatReply(reply.result),
      sources,
    };
    store.addResearch(report);
    log('research', 'info', `Research finished: ${query}`);
    return { status: 200, body: { success: true, message: 'ok', data: report } };
  }

  if (path === '/vision' && m === 'POST') {
    return fail(501, 'Image analysis runs through screen capture in this build. Use SCREEN in the dashboard footer.');
  }

  if (path === '/computer/windows' && m === 'GET') return { status: 200, body: { windows: [] } };
  if (path === '/computer/action' && m === 'POST') {
    const tool = String((body as { tool?: string }).tool ?? '');
    const args = ((body as { arguments?: Record<string, unknown> }).arguments ?? {});
    if (tool === 'computer.launch') {
      const reply = await (await pipe()).call('ToolInvoke', { verb: 'open_app', args: { exe_id: String(args.app ?? '') } });
      if (!reply.ok) return fail(422, reply.error?.message || 'That app could not be opened.');
      log('computer', 'info', `Launched ${String(args.app)}.`);
      return { status: 200, body: { ok: true } };
    }
    if (tool === 'gaming.mode') {
      store.writeConfig({ ...store.readConfig(), gaming_mode: Boolean(args.enabled) });
      return { status: 200, body: { ok: true } };
    }
    return fail(422, 'This action is not available in this build.');
  }

  if (path === '/gaming' && m === 'GET') {
    const status = await buildStatus();
    return { status: 200, body: {
      steam_installed: false, games: [], game_processes: [],
      gaming_mode: Boolean(configValues().gaming_mode),
      fps_available: false,
      fps_detail: 'FPS measurement needs a game capture source; it is not available in this build.',
      system: { cpu_percent: status.metrics.cpu_percent, memory_percent: status.metrics.memory_percent },
    } };
  }

  if (path === '/productivity/briefing' && m === 'GET') {
    const tasks = store.listRecords('tasks').filter((t) => t.status !== 'done');
    const notices = store.listNotices().filter((n) => !n.read);
    const soon = Date.now() + 24 * 3600 * 1000;
    const reminders = store.listSchedules().filter((s) => s.status === 'active' && Date.parse(s.due_at) <= soon && Date.parse(s.due_at) > Date.now() - 3600 * 1000);
    return { status: 200, body: {
      day: nowIso(),
      open_task_count: tasks.length,
      unread_notices: notices.length,
      open_tasks: tasks.slice(0, 10).map((t) => ({ id: t.id, title: t.title })),
      reminders: reminders.slice(0, 10).map((r) => ({ id: r.id, title: r.title, due_at: r.due_at })),
      viewed_at: store.briefingViewed(),
      calendar: { detail: 'Times use your local timezone. Reminders persist on this device.' },
    } };
  }
  if (path === '/productivity/briefing/viewed' && m === 'POST') {
    store.setBriefingViewed(nowIso());
    return { status: 200, body: { ok: true } };
  }

  return fail(404, `Unknown endpoint: ${m} ${path}`);
}

export function calendarText(): string {
  const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//AURA//Reminders//EN'];
  for (const s of store.listSchedules()) {
    if (s.status !== 'active') continue;
    lines.push('BEGIN:VEVENT', `UID:${s.id}`, `DTSTAMP:${new Date().toISOString().replace(/[-:]/g, '').split('.')[0]}Z`,
      `DTSTART:${new Date(s.due_at).toISOString().replace(/[-:]/g, '').split('.')[0]}Z`,
      `SUMMARY:${s.title}`, 'END:VEVENT');
  }
  lines.push('END:VCALENDAR');
  return lines.join('\r\n');
}

export function calendarBlob(): Blob {
  return new Blob([calendarText()], { type: 'text/calendar' });
}

// ── shared helpers ──────────────────────────────────────────────────────────

const recentLogs: LogEvent[] = [];
export function rememberLog(entry: LogEvent): void {
  recentLogs.unshift(entry);
  if (recentLogs.length > 80) recentLogs.pop();
}
function safeJson(raw: string): unknown {
  try {
    return JSON.parse(raw);
  } catch {
    return {};
  }
}

async function tauriCommand(name: string, args: Record<string, unknown>): Promise<boolean> {
  const tauri = (globalThis as unknown as { __TAURI__?: { core?: { invoke?: Function } } }).__TAURI__;
  const invoke = tauri?.core?.invoke;
  if (!invoke) return false;
  try {
    await (invoke as Function)(name, args);
    return true;
  } catch {
    return false;
  }
}

function memoryToRecord(item: { id: string; kind: string; text: string; created_at: number; provenance?: string; confidence?: number }): WorkspaceRecord & { text: string; confidence?: number; provenance?: string } {
  const [title = '', ...rest] = item.text.split('\n');
  return {
    id: item.id, kind: 'memory', title: title.slice(0, 120), content: rest.join('\n'),
    // v13.23 — the Memory page needs the full untruncated text (the 120-char
    // title slice would silently cut long memories); records keep title/content.
    text: item.text,
    status: 'open', memory_type: item.kind,
    ...(typeof item.confidence === 'number' ? { confidence: item.confidence } : {}),
    ...(item.provenance ? { provenance: item.provenance } : {}),
    created_at: new Date(item.created_at * 1000).toISOString(),
    updated_at: new Date(item.created_at * 1000).toISOString(),
  };
}

// Built-in tool registry (contracts/tools.schema.json, risk → permission level).
/** v13.0 — the real capability registry, generated from the contract by
 *  `agent/gen_contracts.py`. The Skills page renders this; the policy engine
 *  enforces the same list. Nothing here is invented by the UI. */
export interface ToolRegistryRow {
  verb: string; risk_class: string; requires_approval: boolean; verdict: string;
  scope: string; category: string; description: string; args: string;
}
export const toolRegistry = toolRegistryJson as ToolRegistryRow[];
export const voiceToolNames = (voiceToolsJson as Array<{ name: string }>).map((t) => t.name);

export const SKILLS: Skill[] = toolRegistry.map((t) => ({
  name: t.verb,
  description: `${t.description} (${t.category})`,
  permission_level: t.verdict === 'DENY' ? 3 : t.requires_approval ? 2 : t.risk_class === 'R1' ? 1 : 0,
}));

// The reminders ticker — a due schedule becomes a real notice + toast.
if (typeof window !== 'undefined') {
  window.setInterval(() => {
    for (const s of store.listSchedules()) {
      if (s.status !== 'active') continue;
      const due = Date.parse(s.due_at);
      if (Number.isNaN(due) || due > Date.now()) continue;
      if (s.interval_seconds) {
        store.cancelSchedule(s.id);
        store.addSchedule(s.title, new Date(due + s.interval_seconds * 1000).toISOString(), s.interval_seconds);
      } else {
        store.cancelSchedule(s.id);
      }
      const notice = store.addNotice(s.title, `Scheduled for ${new Date(s.due_at).toLocaleString()}.`, 'reminders');
      emitNotification({ title: notice.title, body: notice.body });
    }
  }, 30_000);
}
