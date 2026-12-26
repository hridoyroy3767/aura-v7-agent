/**
 * Gen-1 desktop bridge shim — makes the Gen-1 UI run on the AURA engine.
 *
 * The Gen-1 UI talks only through `window.aura` (AuraBridge in lib/api.ts).
 * This file implements that contract on top of AURA's in-page bridge:
 *   • /v1/chat            → AURA bridge /chat (real replies, real memory contract)
 *   • /v1/agent/start|stop→ AURA bridge /voice/start|stop — the AURA Gemini Live
 *                           voice engine (VoiceEngine.tsx), NOT any other stack
 *   • /v1/settings|secrets→ deep-merged local store (+ OS keyring for the
 *                           Gemini key via /voice/credential where wired)
 *   • /v1/memory            → AURA bridge /records/memory (runtime store, v13.23)
 *   • /v1/tasks|notes|conversations|soul|logs → local stores (honest
 *     empty states until each surface is wired to the runtime, one by one)
 *   • events              → bridge `voice`/`events` channels translated into the
 *     Gen-1 event vocabulary (hello, voice.level, agent.state_changed, feed)
 */
import { getCurrentWindow } from '@tauri-apps/api/window';
import { handleApi } from '../../bridge/backend';
import { handleTranscript, resetTranscriptTurn } from './transcript';
import { emit, subscribe } from '../../bridge/events';
import type { AuraBridge } from './api';
import { toast } from './store';
import { emotionFlagOn, voiceLevels } from './emotionVoice';

type Rec = Record<string, unknown>;
export type AgentState =
  | 'STOPPED' | 'STARTING' | 'LISTENING' | 'READY' | 'THINKING' | 'SPEAKING'
  | 'EXECUTING' | 'RECONNECTING' | 'DEGRADED' | 'STOPPING' | 'ERROR';

const KEY = 'aura.gen1.v1';
const BOOT = Date.now();

/* ── local persistence ─────────────────────────────────────────────── */
function loadAll(): Rec {
  try { return JSON.parse(localStorage.getItem(KEY) ?? '{}') as Rec; } catch { return {}; }
}
function saveAll(all: Rec): void { localStorage.setItem(KEY, JSON.stringify(all)); }
function load<T>(name: string, fallback: T): T {
  const all = loadAll();
  const v = all[name];
  return (v !== undefined ? v : fallback) as T;
}
function save(name: string, value: unknown): void {
  const all = loadAll(); all[name] = value; saveAll(all);
}
function deepMerge<T>(base: T, patch: unknown): T {
  if (patch === null || typeof patch !== 'object' || Array.isArray(patch)) return patch as T;
  const out: Rec = { ...(base as Rec) };
  for (const [k, v] of Object.entries(patch as Rec)) {
    const cur = out[k];
    out[k] = (cur !== null && typeof cur === 'object' && !Array.isArray(cur) && v !== null && typeof v === 'object' && !Array.isArray(v))
      ? deepMerge(cur, v) : v;
  }
  return out as T;
}
const uid = () => Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
const nowIso = () => new Date().toISOString();

/** v10.0 — fill EMPTY provider fields with the
 * prefilled defaults (the user's own working configuration: Google's
 * OpenAI-compatible endpoint + models/gemini-3.5-flash-lite, Groq/OpenRouter
 * endpoints). Existing values are never replaced — only blanks are filled, so a
 * fresh install or an old profile lands configured instead of empty. */
function normalizeSettings(input: unknown): typeof DEFAULT_SETTINGS {
  const s = deepMerge(DEFAULT_SETTINGS, input ?? {}) as typeof DEFAULT_SETTINGS;
  const providers = s.providers as unknown as Record<string, Record<string, unknown>>;
  for (const id of ['nemotron', 'groq', 'openrouter']) {
    const section = providers[id] ?? (providers[id] = {});
    const defaults = ((DEFAULT_SETTINGS.providers as unknown as Record<string, Record<string, unknown>>)[id] ?? {});
    for (const field of ['endpoint', 'modelId']) {
      if (!String(section[field] ?? '').trim() && String(defaults[field] ?? '').trim()) {
        section[field] = defaults[field];
      }
    }
  }
  // v13.2 — the appearance setting is exactly 'dark' (the original STONIC look)
  // or 'light'. Anything else — an old profile, a hand-edited store — is 'dark'.
  const ui = s.ui as unknown as Record<string, unknown>;
  if (ui.theme !== 'light') ui.theme = 'dark';
  return s;
}

/** v10.0 — the Gemini Live voice picked in Settings actually drives the live
 * session now ("Applies the next time you press START AI"). */
export function gen1VoiceName(): string {
  try {
    const s = normalizeSettings(load('settings', DEFAULT_SETTINGS));
    const voice = String((s.providers.geminiLive as Rec).voice ?? '').trim();
    return voice || 'Kore';
  } catch { return 'Kore'; }
}

/* ── defaults (every option the Gen-1 settings surface reads) ───────── */
export const DEFAULT_SETTINGS = {
  providers: {
    // v10.0 — prefilled with the user's own working configuration
    // (their screenshot: Google's OpenAI-compatible endpoint + gemini-3.5-flash-lite).
    nemotron: { endpoint: 'https://generativelanguage.googleapis.com/v1beta/openai', modelId: 'models/gemini-3.5-flash-lite', timeoutSeconds: 120, subModelId: '' },
    // v10.0 — the user runs three reasoning APIs: Gemini (the slot above), Groq,
    // OpenRouter. Endpoints prefilled so pasting a key is enough; Test connection
    // lists the models each key can use, exactly like the reference app.
    groq: { endpoint: 'https://api.groq.com/openai/v1', modelId: '' },
    openrouter: { endpoint: 'https://openrouter.ai/api/v1', modelId: '' },
    geminiLive: { modelId: 'gemini-3.8-live', voice: 'Kore', inputDeviceId: null, outputDeviceId: null, vadSensitivity: 'medium', allowInterruption: true },
    tavily: { searchDepth: 'basic', maxResults: 5, includeDomains: [] as string[] },
    // v11.0 — internet research runs through OpenRouter now (the user's call:
    // "Tavily recharch er jaygay openrouter er API boasate cai"). The key lives in
    // the OpenRouter provider card above; no separate search key is needed.
    research: { maxResults: 8 },
  },
  voice: { enabled: true },
  memory: { automatic: true, retentionDays: null as number | null, categories: ['semantic', 'preference', 'episodic', 'task_outcome'] },
  computerUse: {
    enabled: true, screenObservation: true, overlaysEnabled: true, screenOutlineEnabled: true,
    activityPillEnabled: true, customCursorEnabled: true,  // v13.22.2: confirmHighRisk removed (no approval step exists)
    monitorIndex: 0, emergencyStopShortcut: 'CommandOrControl+Alt+Shift+S',
  },
  limits: { maxConcurrentTasks: 3, maxConcurrentSubagents: 2, maxReplans: 2 },
  startup: { launchAtLogin: false, startAgentOnLaunch: false },
  ui: { reducedMotion: false, autoConnectOnSend: true, theme: 'dark' as 'dark' | 'light' },
};
export const DEFAULT_SOUL = {
  // v13.21: mirrors orchestration/soul.py DEFAULT_SOUL — the runtime store
  // is now the source of truth (this copy only seeds the pre-load paint).
  name: 'AURA',
  identity: 'AURA — a bilingual (Bangla and English) assistant who does real work on this computer through tools. Speak as AURA: warm, capable, and honest about what was actually done.',
  style: 'Friendly and clear. Lead with the main point, then the useful detail. Keep replies natural and brief unless depth is asked. Never invent results, names, or facts — if you do not know, say so and check with a tool.',
  principles: [
    'Answer in the language (and script) the user used.',
    'Report only what tools actually returned; never claim an action succeeded without its result.',
    "Act directly on the user's instruction. A few high-impact actions (deleting, sending, submitting, emptying the Recycle Bin, shutting down) show the user an Allow/Deny confirmation first — that is expected and safe: proceed once allowed, and never claim such an action ran before its result actually returns.",
    'If something is missing or fails, say so plainly and offer the next step.',
    'Personal facts come from saved memory/tools first; if nothing is saved, say it is not saved — never guess.',
  ] as string[],
};

/* ── small log ring (Logs tabs) ────────────────────────────────────── */
const logRing: Array<{ ts: string; level: string; component: string; msg: string }> = [];
function logLine(level: string, component: string, msg: string): void {
  logRing.push({ ts: nowIso(), level, component, msg });
  if (logRing.length > 400) logRing.shift();
}

/* ── agent + voice state (drives the orb) ──────────────────────────── */
let agentState: AgentState = 'STOPPED';
let agentReason: string | null = null;
let agentError: unknown = null;
let voiceActive = false;

function snap() {
  return {
    state: agentState, reason: agentReason, error: agentError, voice_active: voiceActive,
    can_start: ['STOPPED', 'ERROR'].includes(agentState),
    can_stop: !['STOPPED', 'STOPPING', 'ERROR'].includes(agentState),
    active_tasks: load<any[]>('tasks', []).filter((t) => t.status === 'RUNNING').length,
  };
}

/* ── the bridge ────────────────────────────────────────────────────── */
type Handler<T> = (payload: T) => void;
function channel<T>(replay = false) {
  const subs = new Set<Handler<T>>();
  let last: { v: T } | null = null;
  return {
    // replay channels hand the last value to every NEW subscriber: the
    // service 'ready' event is emitted at install time (before React mounts)
    // and must not be lost — v9.4 (START AI was disabled forever without it).
    on(cb: Handler<T>) {
      if (replay && last) { try { cb(last.v); } catch { /* isolated */ } }
      subs.add(cb); return () => { subs.delete(cb); };
    },
    emit(payload: T) {
      if (replay) last = { v: payload };
      for (const cb of [...subs]) { try { cb(payload); } catch { /* isolated */ } }
    },
  };
}

const eventCh = channel<Rec>();
/** Approval ids currently shown on the Allow/Deny banner — their confirm
 *  decision belongs to the runtime (ConfirmResult), not the local task list. */
const pendingApprovalIds = new Set<string>();
const serviceCh = channel<{ state: string; detail: string | null }>(true);
let restartInFlight: Promise<void> | null = null;
const winStateCh = channel<{ maximized: boolean }>(true);
const emergencyCh = channel<void>();
const shortcutCh = channel<{ accelerator: string | null; requested: string }>();

function emitAgent(next: AgentState, reason: string | null = null, error: unknown = null): void {
  const from = agentState;
  agentState = next; agentReason = reason; agentError = error;
  if (next === 'STOPPED' || next === 'ERROR') voiceActive = false;
  if (['LISTENING', 'SPEAKING', 'THINKING', 'EXECUTING'].includes(next)) voiceActive = true;
  eventCh.emit({
    type: 'agent.state_changed', timestamp: nowIso(),
    payload: { from, to: next, reason, error, voice_active: voiceActive },
  });
}

function emitHello(): void {
  eventCh.emit({ type: 'hello', timestamp: nowIso(), state: snap() });
}

/* v13.25.1 — live audio counters for System Status (reset per session) */
let audioFrameCount = 0;
let lastAudioFrameTs = 0;
let lastAudioLevelIn = 0;
/* v13.25.2 — authoritative MEASURED stats from the engine (cumulative mic
   frame counter, per-turn aggregates, diagnostics). When present these win
   over the local level-frame counting below, which remains only as a
   pre-stats fallback (both are real signals now — no fabricated levels). */
let latestAudioStats: Rec | null = null;
/* v13.25.3 — utterance correlation stores. Completed utterances (by engine
   id) await their final transcript; each id is consumed AT MOST once, and
   only within the correlation window — a delayed or duplicate transcript
   can never inherit stale audio. */
const utteranceLog = new Map<number, Rec>();
const consumedUtterances = new Set<number>();
let latestUtterance: Rec | null = null;
let latestEmotionState: Rec | null = null;   // last state_view, for System Status
const UTTERANCE_CORRELATION_WINDOW_MS = 20_000;
/* v13.25.4 — correlation diagnostics (truthful counters for System Status).
   The v13.25.3 oldest-unconsumed rule could attach utterance A's audio to
   transcript B when A→transcript was missing/delayed and B's arrived first.
   Gemini's inputTranscription carries NO utterance id (verified contract:
   {text} only), so an exact-id match is impossible without inventing
   fields. The sound rule instead: attach audio ONLY when exactly one
   candidate can own this transcript (uniqueness proof). Multiple
   candidates ⇒ AMBIGUOUS ⇒ text-only. The 20 s window is cleanup/expiry,
   never the matching mechanism. */
interface CorrStats { completed: number; matched: number; ambiguous: number; expired: number; duplicate: number; textOnly: number; stale: number; lastStatus: string }
const freshCorrStats = (): CorrStats => ({ completed: 0, matched: 0, ambiguous: 0, expired: 0, duplicate: 0, textOnly: 0, stale: 0, lastStatus: 'TEXT_ONLY' });
let corrStats: CorrStats = freshCorrStats();
let lastMatchKey = '';
let lastMatchAt = 0;

/* v13.25.3 — emotion features from the utterance CORRELATED with this final
   transcript. Order: the oldest unconsumed COMPLETED utterance inside the
   correlation window; else the still-live utterance (server finalized the
   transcript before local hangover elapsed — its snapshot is this speech).
   Either way the utterance id is consumed exactly once. No correlation ⇒
   {} ⇒ text-only analysis with voice features explicitly unavailable —
   stale audio is NEVER attached to a new transcript (v13.25.2's local
   level-buffer fallback was exactly that failure mode and is gone).
   `rate` = transcript CHARS/sec over the measured window (Python contract). */
function utteranceFeaturesOf(snap: Rec, spoken: string): { energy: number; variation: number; rate: number } {
  const windowSeconds = Math.max(0.5, Number(snap.windowSeconds ?? 0));
  return {
    energy: Number(snap.energy ?? 0),
    variation: Number(snap.variation ?? 0),
    rate: Math.round((spoken.length / windowSeconds) * 1000) / 1000,
  };
}

function purgeExpiredUtterances(now: number): void {
  for (const [id, u] of [...utteranceLog.entries()]) {
    if (now - Number(u.endedAt ?? 0) > UTTERANCE_CORRELATION_WINDOW_MS) {
      utteranceLog.delete(id);
      // an unconsumed record reaching expiry never got its transcript —
      // count it once, then it can never contaminate a later transcript
      if (!consumedUtterances.has(id)) corrStats.expired += 1;
      consumedUtterances.delete(id);
    }
  }
}

/**
 * v13.25.4 correlation contract — see corrStats comment above. Returns
 * measured features ONLY on a uniqueness-proven match; every other outcome
 * is {} (text-only analysis, voice features explicitly unavailable):
 *  - live utterance active + any completed candidate  → AMBIGUOUS
 *  - live active, no completed candidate              → MATCHED (live)
 *  - exactly one completed candidate                  → MATCHED
 *  - ≥2 completed candidates                          → AMBIGUOUS
 *  - same final text redelivered with no new utterance → DUPLICATE
 *  - no candidate                                     → TEXT_ONLY
 */
/* v13.25.9 — tightening (user P1, 2026-12-26): uniqueness alone is NOT proof
   of identity. A sole pending candidate can be a STALE utterance whose own
   transcript was lost, while the arriving transcript belongs to speech our
   local endpointing never segmented (too quiet / too short). Two more
   guards therefore gate every attach, and failure degrades to text-only:
   (a) FRESHNESS — a completed candidate must have ended within
       CORR_FRESH_MS of the transcript's arrival. Server final transcripts
       normally land ~0–2 s after speech end (local hangover is 1.5 s), so
       4 s is generous headroom that still rejects the stale-survivor case.
   (b) RATE SANITY — words-per-second of (transcript, candidate duration)
       must be speakable (0.5–8). A 20 s utterance cannot own a 2-word
       transcript; a 0.3 s blip cannot own 15 words. Gross mismatches only —
       normal speech (2–4 w/s) is never near the bounds.
   Even with both guards the attach stays an INFERENCE (Gemini sends no
   utterance id) — diagnostics say so; the counters count inferences. */
const CORR_FRESH_MS = 4000;
function rateImplausible(durationMs: number, words: number): boolean {
  if (!Number.isFinite(durationMs) || durationMs <= 0) return words > 0;
  const wps = words / (durationMs / 1000);
  if (durationMs >= 700 && (wps < 0.5 || wps > 8)) return true;
  if (words >= 5 && wps > 8) return true;
  return false;
}
function correlateUtterance(spoken: string): { energy?: number; variation?: number; rate?: number } {
  const now = Date.now();
  purgeExpiredUtterances(now);
  const textKey = spoken.trim().toLowerCase();
  // Duplicate guard (v13.25.4): the identical final text redelivered within
  // 2 s of the match that consumed its utterance can never take a SECOND
  // utterance's audio — even if another utterance completed meanwhile.
  // Legitimate repetition (≥2 s later, after actually speaking again) is
  // unaffected; a faster-than-2s repeat degrades to text-only audio-wise —
  // the safe direction. (The transcript pipeline already finalizes each
  // turn exactly once; this is defense in depth at the correlation seam.)
  if (textKey && textKey === lastMatchKey && now - lastMatchAt <= 2000) {
    corrStats.duplicate += 1;
    corrStats.lastStatus = 'DUPLICATE';
    return {};
  }
  const done = [...utteranceLog.values()]
    .filter((u) => !consumedUtterances.has(Number(u.id)) && Number(u.endedAt ?? 0) <= now);
  const live = latestUtterance;
  const liveActive = !!live && Number(live.id) > 0 && live.state !== 'idle'
    && !consumedUtterances.has(Number(live.id));
  const matched = (snap: Rec) => {
    consumedUtterances.add(Number(snap.id));
    corrStats.matched += 1;
    corrStats.lastStatus = 'MATCHED';
    lastMatchKey = textKey; lastMatchAt = now;
    return utteranceFeaturesOf(snap, spoken);
  };
  const words = spoken.trim() ? spoken.trim().split(/\s+/).length : 0;
  if (liveActive) {
    if (done.length) {
      corrStats.ambiguous += 1;
      corrStats.lastStatus = 'AMBIGUOUS';
      return {};
    }
    // v13.25.9: even a lone live utterance must pass the rate sanity guard
    // (a delayed final from PREVIOUS speech arriving during new speech must
    // not inherit the new utterance's audio).
    const liveDuration = now - Number(live.startedAt ?? now);
    if (rateImplausible(liveDuration, words)) {
      corrStats.ambiguous += 1;
      corrStats.lastStatus = 'AMBIGUOUS';
      return {};
    }
    return matched(live);
  }
  if (done.length === 1) {
    const cand = done[0]!;
    const endedAt = Number(cand.endedAt ?? 0);
    if (now - endedAt > CORR_FRESH_MS) {
      // v13.25.9: stale sole candidate — its transcript was probably lost
      // and this text likely belongs to speech we never segmented. Text-only.
      corrStats.stale += 1;
      corrStats.lastStatus = 'STALE';
      return {};
    }
    if (rateImplausible(endedAt - Number(cand.startedAt ?? endedAt), words)) {
      corrStats.ambiguous += 1;
      corrStats.lastStatus = 'AMBIGUOUS';
      return {};
    }
    return matched(cand);
  }
  if (done.length > 1) {
    corrStats.ambiguous += 1;
    corrStats.lastStatus = 'AMBIGUOUS';
    return {};
  }
  corrStats.textOnly += 1;
  corrStats.lastStatus = 'TEXT_ONLY';
  return {};
}

/* voice channel → agent states + orb levels (the AURA voice engine reports) */
function wireVoice(): void {
  subscribe('voice', (frame) => {
    let data: Rec = {};
    try { data = JSON.parse(frame.data) as Rec; } catch { return; }
    if (data.type === 'audioStats') {
      // v13.25.2 — measured stats frame from VoiceEngine (real PCM-derived).
      // v13.25.3 — plus utterance correlation data (live snapshot + the
      // completed-utterance queue keyed by engine utterance id).
      latestAudioStats = data;
      if (data.utterance && typeof data.utterance === 'object') latestUtterance = data.utterance as Rec;
      const doneList = data.completedUtterances;
      if (Array.isArray(doneList)) {
        for (const u of doneList as Rec[]) {
          const id = Number(u.id ?? 0);
          if (id > 0) {
            if (!utteranceLog.has(id)) corrStats.completed += 1;
            utteranceLog.set(id, u);
          }
        }
        while (utteranceLog.size > 8) {
          const oldest = Math.min(...utteranceLog.keys());
          utteranceLog.delete(oldest);
          consumedUtterances.delete(oldest);
        }
      }
      return;
    }
    if (data.type === 'level') {
      const inn = Number(data.in ?? 0), out = Number(data.out ?? 0);
      // v13.25.1 — System Status audio counters are REAL now (they were
      // hardcoded 0/null): count level frames, remember the last one.
      audioFrameCount += 1;
      lastAudioFrameTs = Date.now();
      lastAudioLevelIn = Math.max(0, Math.min(1, inn));
      // v13.25 — feed the mic level into the emotion buffer (coarse energy
      // features only; cleared on each final user turn below).
      voiceLevels.push(inn, Date.now());
      eventCh.emit({ type: 'voice.level', payload: { level: Math.max(inn, out), direction: out > inn ? 'out' : 'in' } });
      return;
    }
    if (data.type === 'transcript') {
      // v13.12 — the Transcript Manager: voice STT/TTS text lands in the SAME
      // chat draft + messages array typed chat uses (never a second system).
      handleTranscript({
        type: 'transcript',
        role: data.role === 'assistant' ? 'assistant' : 'user',
        text: String(data.text ?? ''),
        final: Boolean(data.final),
        interrupted: Boolean(data.interrupted),
      });
      if (data.final) {
        eventCh.emit({ type: 'voice.transcript', timestamp: nowIso(),
                       payload: { role: String(data.role ?? 'user'), text: String(data.text ?? '').slice(0, 120) } });
        if (String(data.role ?? 'user') !== 'assistant') {
          // v13.24 — automatic memory from voice: the user's own final words,
          // fire-and-forget. The runtime's Automatic-memory toggle decides.
          const spoken = String(data.text ?? '').trim();
          if (spoken.length >= 8) void bridgeCall('POST', '/records/memory/extract', { text: spoken });
          // v13.25.2 — voice emotion: the user's final words + REAL measured
          // features (engine turn aggregates; local level buffer as fallback).
          // The runtime analysis returns the updated guidance, which is
          // pushed into the LIVE session as an emotionHint frame (VoiceEngine
          // turns it into a docs-supported contextUpdate) — so adaptation
          // now lands per-turn, not only at the next session start. Toggle
          // OFF posts nothing and clears any stale guidance.
          if (spoken.length >= 8) {
            if (!emotionFlagOn()) {
              emit('voice', { type: 'emotionHint', text: '' });
            } else {
              void (async () => {
                const feats = correlateUtterance(spoken);
                const r = await bridgeCall('POST', '/records/emotion/voice', { text: spoken, ...feats });
                const st = ((r.data ?? {}) as Rec).state as Rec | undefined;
                // v13.25.3 — a failed/unreachable analysis emits NOTHING:
                // the previous guidance stays (clearing it on a transient
                // error would silently un-steer the session), and success
                // is only ever reported for a result that actually arrived.
                if (!st) return;
                latestEmotionState = st;
                const text = [st.delivery, st.hint]
                  .filter((x): x is string => typeof x === 'string' && x.trim().length > 0)
                  .join('\n\n');
                emit('voice', { type: 'emotionHint', text });
              })();
            }
          }
          voiceLevels.clear();
        }
      }
      return;
    }
    if (data.type === 'state') {
      const st = String(data.state ?? 'off');
      const detail = data.detail ? String(data.detail) : null;
      if (st === 'connecting') { resetTranscriptTurn(); audioFrameCount = 0; lastAudioFrameTs = 0; lastAudioLevelIn = 0; latestAudioStats = null; latestUtterance = null; latestEmotionState = null;
        utteranceLog.clear(); consumedUtterances.clear();
        corrStats = freshCorrStats(); lastMatchKey = ''; lastMatchAt = 0; }
      if (st === 'off') emitAgent('STOPPED');
      else if (st === 'connecting') emitAgent('STARTING', detail);
      else if (st === 'listening') emitAgent('LISTENING', detail);
      else if (st === 'speaking') emitAgent('SPEAKING', detail);
      else if (st === 'thinking') emitAgent('THINKING', detail);
      else if (st === 'muted') emitAgent('LISTENING', detail);
      else if (st === 'error') emitAgent('ERROR', detail, { settings_link: 'voice', message: detail });
    }
  });
}

/* the AURA events channel → Gen-1 feed + logs */
function wireEvents(): void {
  subscribe('events', (frame) => {
    let ev: Rec = {};
    try { ev = JSON.parse(frame.data) as Rec; } catch { return; }
    const payload = (ev.payload ?? {}) as Rec;
    const kind = String(ev.type ?? '');
    if (kind === 'conversation') {
      const role = String(payload.role ?? 'assistant');
      const text = String(payload.content ?? payload.text ?? '').slice(0, 80);
      eventCh.emit({ type: 'chat.message', timestamp: nowIso(), payload: { role, text } });
      logLine('INFO', 'chat', `${role}: ${text}`);
    } else if (kind === 'generation') {
      const phase = String(payload.phase ?? '');
      if (phase === 'start') { emitAgent(agentState === 'STOPPED' ? 'STARTING' : 'THINKING'); eventCh.emit({ type: 'tool.started', payload: { tool: 'answer' } }); }
      if (phase === 'end') { eventCh.emit({ type: 'tool.finished', payload: { tool: 'answer' } }); if (agentState === 'THINKING') emitAgent(voiceActive ? 'LISTENING' : 'READY'); }
    } else if (kind === 'notification') {
      eventCh.emit({ type: 'notice', timestamp: nowIso(), payload: { text: String((payload.message ?? payload.text ?? '')).slice(0, 80) } });
      logLine('INFO', 'notice', String(payload.message ?? ''));
    } else if (kind === 'panel') {
      logLine('INFO', 'panel', String(payload.action ?? kind));
    } else if (kind === 'task.confirmation') {
      const taskId = String(payload.task_id ?? '');
      if (taskId) pendingApprovalIds.add(taskId);
      eventCh.emit({ type: 'task.confirmation', timestamp: nowIso(), task_id: taskId, payload });
      logLine('WARN', 'policy', String(payload.question ?? 'Approval required'));
    } else if (kind === 'task.completed' || kind === 'task.failed' || kind === 'task.cancelled') {
      const taskId = String(payload.task_id ?? '');
      if (taskId) pendingApprovalIds.delete(taskId);
      eventCh.emit({ type: kind, timestamp: nowIso(), task_id: taskId, payload });
    }
  });
}

/* ── /v1 API router ────────────────────────────────────────────────── */
/** v13.0 — runtime task record → the shape the Gen-1 Tasks view renders. */
function tsIso(v: unknown): string {
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0) return nowIso();
  try { return new Date(n * 1000).toISOString(); } catch { return nowIso(); }
}
function mapRuntimeTask(t: Rec): Rec {
  const actions = Number(t.actions ?? 0);
  const ok = Number(t.actions_ok ?? 0);
  return {
    id: String(t.id ?? ''), goal: String(t.goal ?? ''),
    status: String(t.state ?? 'unknown').toUpperCase(),
    progress: { completed: ok, total: Math.max(actions, ok), verified: ok },
    steps: [], events: [],
    error_summary: t.error_code ? String(t.error_code) : null,
    parent_task_id: null,
    created_at: tsIso(t.started_at),
  };
}

async function bridgeCall(method: string, path: string, body?: unknown, headers?: Rec): Promise<{ status: number; data: unknown }> {
  try {
    const res = await handleApi(method, path, typeof body === 'string' ? body : body === undefined ? undefined : JSON.stringify(body), headers as Record<string, string> | undefined);
    return { status: res.status, data: res.body };
  } catch (e) {
    return { status: 500, data: { error: { code: 'E_BRIDGE', message: e instanceof Error ? e.message : String(e) } } };
  }
}

/* v13.23 — Memory page ↔ runtime store. The page speaks STONIC-era types
 * (semantic/preference/episodic/task_outcome); runtime kinds are
 * fact/preference/project/other. Mapped both ways; unknown values fall back
 * to fact/semantic — never silently dropped. */
const MEM_KIND_BY_UI: Record<string, string> = { semantic: 'fact', preference: 'preference', episodic: 'other', task_outcome: 'project' };
const UI_TYPE_BY_KIND: Record<string, string> = { fact: 'semantic', preference: 'preference', project: 'task_outcome', other: 'episodic' };
const memKindFor = (uiType: unknown): string =>
  MEM_KIND_BY_UI[String(uiType ?? '').trim().toLowerCase()] ?? 'fact';
function memToPage(r: Rec): Rec {
  const text = String(r.text ?? (r.content ? `${String(r.title ?? '')}\n${String(r.content)}` : r.title ?? '')).trim();
  const kind = String(r.memory_type ?? 'fact');
  return {
    id: String(r.id ?? ''),
    content: text,
    memory_type: UI_TYPE_BY_KIND[kind] ?? 'semantic',
    importance: typeof r.confidence === 'number' ? r.confidence : 0.5,
    created_at: String(r.created_at ?? ''),
    ...(r.provenance === 'automatic' ? { source_type: 'automatic' } : {}),
  };
}
function memErrRoute(r: { status: number; data: unknown }): { status: number; data: Rec } {
  const d = (r.data ?? {}) as Rec;
  const err = (d.error as Rec | undefined) ?? {};
  const message = String(err.message ?? d.detail ?? 'Memory could not be reached right now.');
  const code = String(err.code ?? (r.status === 503 ? 'E_RUNTIME_DOWN' : 'E_MEMORY'));
  return { status: r.status, data: { error: { code, message } } };
}
/** v13.23 — one-time import of page-local memories from before the wiring:
 * each is POSTed into the runtime store (tapping Add was always explicit
 * consent) and removed locally only after it lands; failures stay queued. */
async function migrateLegacyMemories(): Promise<void> {
  const legacy = load<any[]>('memory', []);
  if (!legacy.length) return;
  const remaining: any[] = [];
  for (const it of legacy) {
    const text = String(it?.content ?? '').trim();
    if (!text) continue;
    const r = await bridgeCall('POST', '/records/memory', { text, kind: memKindFor(it.memory_type ?? it.type), confirm_memory: true });
    if (r.status >= 300) remaining.push(it);
  }
  save('memory', remaining);
}

/* v13.24 — Settings → Memory (automatic/categories/retention) mirrors into
 * the runtime store: extraction and pruning obey exactly what this page
 * shows. Called on every settings save and once at boot. */
async function syncMemoryPrefs(): Promise<void> {
  try {
    const s = load('settings', DEFAULT_SETTINGS) as typeof DEFAULT_SETTINGS;
    const mem = (s.memory ?? {}) as { automatic?: boolean; categories?: string[]; retentionDays?: number | null };
    await bridgeCall('POST', '/records/memory/prefs', {
      automatic: mem.automatic !== false,
      categories: Array.isArray(mem.categories) ? mem.categories : ['semantic', 'preference', 'episodic', 'task_outcome'],
      retention_days: typeof mem.retentionDays === 'number' ? mem.retentionDays : 0,
    });
  } catch { /* a settings mirror must never break the settings save itself */ }
}

/** The Gen-1 "Enable voice" toggle is the cloud-voice consent surface. */
async function syncVoiceConsent(): Promise<void> {
  const s = load('settings', DEFAULT_SETTINGS) as typeof DEFAULT_SETTINGS;
  await bridgeCall('PATCH', '/config', { voice_cloud_consent: s.voice.enabled === true });
}

async function chatStartIfNeeded(): Promise<void> {
  const s = load('settings', DEFAULT_SETTINGS) as typeof DEFAULT_SETTINGS;
  // v13.9: auto-connect only when the user has actually enabled voice — with
  // voice disabled this path still fired /voice/start, the start errored, and
  // the agent state flipped to ERROR on every single chat send.
  if (s.ui.autoConnectOnSend && s.voice?.enabled === true && ['STOPPED', 'ERROR'].includes(agentState)) {
    await syncVoiceConsent();
    await bridgeCall('POST', '/voice/start', { session_id: 'gen1' });
  }
}

async function api(method: string, path: string, body?: unknown): Promise<{ status: number; data: any }> {
  const m = method.toUpperCase();
  const q = path.indexOf('?') >= 0 ? path.slice(path.indexOf('?')) : '';
  const p = q ? path.slice(0, path.indexOf('?')) : path;
  const params = new URLSearchParams(q);
  logLine('INFO', 'api', `${m} ${path}`);

  /* v13.12 — save-only voice turns: persist into the SAME bridge message
     store /chat writes, register the conversation title like /v1/chat does.
     No model call — the answer was already spoken by the Live voice. */
  if (p === '/v1/transcript' && m === 'POST') {
    const b = (body ?? {}) as Rec;
    const content = String(b.content ?? '');
    const conversationId = String(b.conversation_id ?? '') || 'c' + uid();
    const r = await bridgeCall('POST', '/v1/transcript',
      { role: String(b.role ?? 'user'), content, conversation_id: conversationId });
    if (r.status < 300) {
      const convos = load<any[]>('conversations', []);
      if (String(b.role ?? 'user') === 'user' && content &&
          !convos.some((c) => c.id === conversationId)) {
        convos.unshift({ id: conversationId, title: content.slice(0, 48) || 'Voice turn', created_at: nowIso() });
        save('conversations', convos.slice(0, 60));
      }
    }
    return r as { status: number; data: any };
  }

  /* chat — real AURA replies */
  if (p === '/v1/chat' && m === 'POST') {
    const b = (body ?? {}) as Rec;
    const text = String(b.text ?? '');
    await chatStartIfNeeded();
    const conversationId = String(b.conversation_id ?? '') || 'c' + uid();
    const r = await bridgeCall('POST', '/chat', { content: text, session_id: conversationId });
    const msg = (r.data ?? {}) as Rec;
    if (r.status >= 300) {
      const err = (msg.error ?? {}) as Rec;
      const raw = String(err.message ?? msg.message ?? msg.detail ?? 'Chat failed');
      const mapped = mapErr(raw);
      return { status: r.status, data: { error: {
        code: String(err.code ?? 'E_CHAT'), message: mapped.message,
        hint: raw !== mapped.message ? raw : undefined,
        settings_link: (err.settings_link as string | undefined) ?? mapped.settings_link,
      } } };
    }
    const messageId = String(msg.id ?? 'm' + uid());
    const content = String(msg.content ?? '');
    const convos = load<any[]>('conversations', []);
    if (!convos.some((c) => c.id === conversationId)) {
      convos.unshift({ id: conversationId, title: text.slice(0, 48) || 'Untitled', created_at: nowIso() });
      save('conversations', convos.slice(0, 60));
    }
    return { status: 200, data: { conversation_id: conversationId, message_id: messageId, content, tools: msg.tools ?? [] } };
  }
  if (p === '/v1/conversations' && m === 'GET') return { status: 200, data: { conversations: load('conversations', []) } };
  if (p.startsWith('/v1/conversations/') && m === 'GET') {
    const id = p.slice('/v1/conversations/'.length);
    return { status: 200, data: { messages: load(`messages:${id}`, []) } };
  }
  if (p.startsWith('/v1/conversations/') && m === 'DELETE') {
    const id = p.slice('/v1/conversations/'.length);
    save('conversations', load<any[]>('conversations', []).filter((c) => c.id !== id));
    return { status: 200, data: { ok: true } };
  }

  /* agent + voice — the AURA Gemini Live engine */
  if (p === '/v1/agent/state' && m === 'GET') return { status: 200, data: snap() };
  if (p === '/v1/agent/start' && m === 'POST') {
    // v13.25.1 — voice toggled OFF in Settings: START AI must not scream a
    // consent ERROR (the old flow minted nothing but landed in ERROR state).
    // Stay honestly STOPPED with the reason; text chat keeps working, and
    // enabling voice + START opens the microphone normally.
    const voiceOn = (normalizeSettings(load('settings', DEFAULT_SETTINGS)) as Rec).voice as Rec | undefined;
    if (voiceOn?.enabled !== true) {
      emitAgent('STOPPED', 'Voice is off (Settings → Voice) — typing still works. Enable voice, then press START AI.');
      return { status: 200, data: snap() };
    }
    emitAgent('STARTING');
    await syncVoiceConsent();
    const r = await bridgeCall('POST', '/voice/start', { session_id: 'gen1' });
    const vs = (r.data ?? {}) as Rec;
    if (String(vs.state) === 'error') {
      const mapped = mapErr(String(vs.detail ?? 'Voice could not start'));
      emitAgent('ERROR', mapped.message, { settings_link: mapped.settings_link ?? 'voice', message: mapped.message });
      return { status: 200, data: snap() };
    }
    return { status: 200, data: snap() };
  }
  if (p === '/v1/agent/stop' && m === 'POST') {
    emitAgent('STOPPING');
    await bridgeCall('POST', '/voice/stop', {});
    emitAgent('STOPPED');
    return { status: 200, data: snap() };
  }

  /* settings + secrets (local store; every provider key also goes to the OS keyring) */
  if (p === '/v1/settings' && m === 'GET') {
    const settings = normalizeSettings(load('settings', DEFAULT_SETTINGS));
    const secrets = load('secrets', {}) as Rec;
    return { status: 200, data: { settings, secrets, data_root: 'AURA data folder (per-user)', secret_protection: 'os-keyring' } };
  }
  if (p === '/v1/settings' && m === 'PUT') {
    const merged = normalizeSettings(deepMerge(normalizeSettings(load('settings', DEFAULT_SETTINGS)), body));
    save('settings', merged);
    void syncMemoryPrefs();
    // v9.8/v10.0 — the provider options must reach the runtime, not just this
    // local store: endpoint/model/timeout are written to AURA_HOME/provider_config.json
    // (save_provider_config) and the runtime reads them at call time. v10.0 adds
    // the Groq + OpenRouter sections — the reasoning chain falls back across all
    // three, so every field must land there.
    const providers = (merged as Rec).providers as Rec | undefined;
    const nemo = providers?.nemotron as Rec | undefined;
    const live = providers?.geminiLive as Rec | undefined;
    const groq = providers?.groq as Rec | undefined;
    const openrouter = providers?.openrouter as Rec | undefined;
    const inv = tauriInvoke();
    if (inv && nemo) {
      void inv('save_provider_config', { config: {
        endpoint: String(nemo.endpoint ?? ''),
        modelId: String(nemo.modelId ?? ''),
        timeoutSeconds: Number(nemo.timeoutSeconds ?? 120),
        subModelId: String(nemo.subModelId ?? ''),
        liveModelId: String(live?.modelId ?? ''),
        voice: String(live?.voice ?? ''),
        groq: { endpoint: String(groq?.endpoint ?? ''), modelId: String(groq?.modelId ?? '') },
        openrouter: { endpoint: String(openrouter?.endpoint ?? ''), modelId: String(openrouter?.modelId ?? '') },
        // v11.0 — the internet-research knob (OpenRouter-powered).
        research: { maxResults: Number((providers?.research as Rec | undefined)?.maxResults ?? 8) },
      } }).catch(() => { /* older host or web preview: local settings are still saved */ });
    }
    eventCh.emit({ type: 'settings.changed', timestamp: nowIso() });
    return { status: 200, data: { settings: merged } };
  }
  if (p.startsWith('/v1/secrets/') && m === 'PUT') {
    const provider = p.slice('/v1/secrets/'.length);
    const value = String((body as Rec | undefined)?.value ?? '').trim();
    if (!value) return { status: 422, data: { error: { code: 'E_SCHEMA_INVALID', message: 'Enter a value first.' } } };
    const secrets = load<Rec>('secrets', {});
    const inv = tauriInvoke();
    if (provider === 'geminiLive') await bridgeCall('PUT', '/voice/credential', { key: value });
    if (provider === 'nemotron') await bridgeCall('PUT', '/provider/credential', { key: value, provider: 'nemotron' });
    // v10.0 — Groq / OpenRouter / Tavily each get their own OS-keyring entry so
    // the connection test and the runtime can use the key without it ever sitting
    // in the webview. The local copy below is only the masked "set" flag.
    if ((provider === 'groq' || provider === 'openrouter' || provider === 'tavily') && inv) {
      try {
        await inv('save_provider_api_key', { provider, apiKey: value });
        await inv('sidecar_restart'); // the runtime re-reads its env keys
      } catch {
        return { status: 500, data: { error: { code: 'E_CREDENTIAL_STORE', message: 'The key could not be saved on this device.' } } };
      }
    }
    secrets[provider] = { set: true, masked: '••••' + value.slice(-4) };
    save('secrets', secrets);
    return { status: 200, data: { ok: true, masked: '••••' + value.slice(-4) } };
  }
  if (p.startsWith('/v1/secrets/') && m === 'DELETE') {
    const provider = p.slice('/v1/secrets/'.length);
    const secrets = load<Rec>('secrets', {});
    delete secrets[provider];
    save('secrets', secrets);
    if (provider === 'geminiLive') await bridgeCall('DELETE', '/voice/credential', {}, { 'X-Aura-Confirm': 'delete' });
    if (provider === 'nemotron') await bridgeCall('DELETE', '/provider/credential', {}, { 'X-Aura-Confirm': 'delete' });
    const inv = tauriInvoke();
    if ((provider === 'groq' || provider === 'openrouter' || provider === 'tavily') && inv) {
      try { await inv('remove_provider_api_key', { provider }); } catch { /* already gone */ }
    }
    return { status: 200, data: { ok: true } };
  }
  if (p.startsWith('/v1/providers/') && m === 'POST') {
    const id = p.slice('/v1/providers/'.length).replace(/\/test$/, '');
    const invoke = tauriInvoke();
    // v10.0 — remember each test's outcome so System Status can show
    // healthy/failing + latency like the reference app (their provider_state).
    const remember = (pid: string, r: Rec): Rec => {
      const last = load<Rec>('providerTests', {});
      last[pid] = { ok: Boolean(r.ok), latency_ms: r.latency_ms ?? null, error: r.error ?? null, at: nowIso() };
      save('providerTests', last);
      return r;
    };
    if (!invoke) return { status: 200, data: { ok: false, error: '⚠️ Desktop shell unavailable — close and reopen the app.' } };
    const s = normalizeSettings(load('settings', DEFAULT_SETTINGS));
    // v10.0 — REAL connection tests, ported from the reference app. The
    // host (Rust) asks each provider which models the saved key can use and
    // answers in the exact shape the settings Test button renders:
    // { ok, latency_ms, detail, error, live_models, models_error }. The key is
    // read from the OS keyring and never enters the webview. Field bug this
    // fixes: AURA's test only checked that a key existed and never listed a
    // single model — the user asked for the reference behaviour in all three
    // (Gemini, Groq, OpenRouter): pasting an API key and pressing Test must
    // list the key's models there too.
    try {
      if (id === 'geminiLive') {
        const modelId = String(((s.providers as Rec).geminiLive as Rec | undefined)?.modelId ?? '').trim();
        // 1) key + the Live models this key may use + the chosen model among them.
        const list = (await invoke('provider_connection_test', { provider: 'geminiLive', endpoint: '', modelId })) as Rec;
        if (!list.ok || !Array.isArray(list.live_models) || (list.live_models as unknown[]).length === 0) {
          return { status: 200, data: remember(id, list) };
        }
        // 2) v13.3 — open a REAL Live session with the minted one-use token and
        // the user's OWN chosen model. The key + model list are already proven
        // when we get here, so a session hiccup is an AMBER warning with the
        // honest reason (timeout / connection error / server close code) —
        // never a red "Failed" over a working key (the user could not tell
        // what had actually failed — their screenshot, 2026-12-24).
        const t0 = Date.now();
        const chosen = modelId || 'gemini-3.8-live';
        const proven = 'Your key works and the model list below is real.';
        try {
          // v13.21: same Soul the real session gets (best-effort fetch).
          let soulPrompt = '';
          try {
            const sr = await bridgeCall('GET', '/soul');
            soulPrompt = String((sr.data as Rec)?.prompt ?? '');
          } catch { /* built-in instruction only */ }
          const tok = (await invoke('create_gemini_live_token', { voice: gen1VoiceName(), model: chosen, soul: soulPrompt || null, vadSensitivity: null })) as Rec;
          const token = String(tok?.token ?? '');
          // v10.1 field fix: the Rust VoiceToken is serialized camelCase
          // (websocketUrl — see #[serde(rename_all = "camelCase")] in
          // voice.rs).
          const wsUrl = String(tok?.websocketUrl ?? tok?.websocket_url ?? '');
          const setup = tok?.setup;
          if (!token || !wsUrl || !setup) {
            return { status: 200, data: remember(id, { ...list, ok: true, live_ok: false,
              warning: `${proven} The live-session check received an incomplete token answer — press Test connection again.` }) };
          }
          const outcome = await new Promise<{ opened: boolean; reason: string }>((resolve) => {
            let settled = false;
            let ws: WebSocket | null = null;
            const finish = (opened: boolean, reason: string) => {
              if (settled) return;
              settled = true;
              try { ws?.close(); } catch { /* already closed */ }
              resolve({ opened, reason });
            };
            const timer = setTimeout(() => finish(false, 'no answer within 30 seconds — the network to Google may be slow right now'), 30000);
            try {
              ws = new WebSocket(`${wsUrl}?access_token=${encodeURIComponent(token)}`);
            } catch { clearTimeout(timer); resolve({ opened: false, reason: 'the app could not create the WebSocket' }); return; }
            ws.onopen = () => { try { ws?.send(JSON.stringify({ setup })); } catch { clearTimeout(timer); finish(false, 'the setup message could not be sent'); } };
            ws.onmessage = (ev: MessageEvent) => {
              if (typeof ev.data === 'string' && ev.data.includes('setupComplete')) { clearTimeout(timer); finish(true, ''); }
            };
            ws.onerror = () => { clearTimeout(timer); finish(false, 'the connection to the Live endpoint errored (network, proxy or firewall)'); };
            ws.onclose = (ev: CloseEvent) => {
              clearTimeout(timer);
              const code = ev && typeof ev.code === 'number' && ev.code ? ` (code ${ev.code}${ev.reason ? `: ${String(ev.reason).slice(0, 120)}` : ''})` : '';
              finish(false, `the Live server closed the session${code}`);
            };
          });
          if (!outcome.opened) {
            return { status: 200, data: remember(id, { ...list, ok: true, live_ok: false,
              warning: `${proven} The live voice session check did not complete: ${outcome.reason}. Voice may still work — press START AI and speak, or press Test connection again.` }) };
          }
          return { status: 200, data: remember(id, { ...list, ok: true, live_ok: true, latency_ms: Date.now() - t0, detail: 'key works — live voice session opened and closed.' }) };
        } catch (e) {
          return { status: 200, data: remember(id, { ...list, ok: true, live_ok: false,
            warning: `${proven} The live voice session check failed: ${e instanceof Error ? e.message : String(e)}. Voice may still work — press START AI and try.` }) };
        }
      }
      if (id === 'nemotron' || id === 'gemini' || id === 'groq' || id === 'openrouter' || id === 'tavily' || id === 'research') {
        const provider = id === 'gemini' ? 'nemotron' : id;
        const section = (s.providers as Rec)[provider] as Rec | undefined;
        const r = (await invoke('provider_connection_test', {
          provider,
          endpoint: String(section?.endpoint ?? ''),
          modelId: String(section?.modelId ?? ''),
        })) as Rec;
        return { status: 200, data: remember(id, r) };
      }
      return { status: 200, data: { ok: false, error: 'Unknown provider.' } };
    } catch (e) {
      const mapped = mapErr(String(e));
      return { status: 200, data: { ok: false, error: mapped.message } };
    }
  }

  /* status page — honest live numbers where the bridge has them */
  if (p === '/v1/status' && m === 'GET') {
    const r = await bridgeCall('GET', '/status');
    const s = (r.data ?? {}) as any;
    const metrics = s?.metrics ?? {};
    await migrateLegacyMemories();
    const memR = await bridgeCall('GET', '/records/memory', { limit: 300 });
    const memCount = memR.status < 300 && Array.isArray(memR.data) ? memR.data.length : load<any[]>('memory', []).length;
    const secrets = load<Rec>('secrets', {});
    const providers: Rec = {};
    const lastTests = load<Rec>('providerTests', {});
    for (const id of ['nemotron', 'geminiLive', 'research', 'groq', 'openrouter']) {
      // v11.0 — internet research is configured when the OpenRouter key is set.
      const configured = id === 'research' ? Boolean(secrets.openrouter) : Boolean(secrets[id]);
      const last = (lastTests[id] ?? null) as Rec | null;
      providers[id] = {
        configured,
        status: configured ? (last ? (last.ok ? 'healthy' : 'failing') : 'untested') : 'unconfigured',
        latency_ms: last ? last.latency_ms : null,
        error: last ? last.error : null,
        last_checked_at: last ? last.at : null,
        reason: configured ? '' : 'No API key saved yet.',
      };
    }
    return {
      status: 200,
      data: {
        cpu: { percent: Number(metrics.cpu_percent ?? 0), cores: navigator.hardwareConcurrency ?? 4 },
        memory: { percent: Number(metrics.memory_percent ?? 0), used_gb: Number(metrics.memory_used_gb ?? 0), total_gb: Number(metrics.memory_total_gb ?? 0) },
        network: { down_kbps: 0, up_kbps: 0 },
        disk: { free_gb: 0, total_gb: 0, data_root: 'AURA data folder (per-user)' },
        providers,
        agent: { state: agentState, reason: agentReason },
        audio: (() => {
          // v13.25.2 — measured values from the engine when available:
          // frames_received is the engine's processed-mic-frame counter,
          // levels are real RMS-derived; output_level is the measured
          // playback level (null = unavailable, never fabricated).
          const stats = latestAudioStats;
          const diag = (stats?.diagnostics ?? null) as Rec | null;
          const truncId = (v: unknown) => (typeof v === 'string' && v ? v.slice(0, 12) : null);
          return {
            voice_active: voiceActive,
            frames_received: stats ? Number(stats.micFrames ?? 0) : audioFrameCount,
            last_frame_age_s: stats
              ? (stats.lastMicFrameTs ? Math.round(((Date.now() - Number(stats.lastMicFrameTs)) / 1000) * 10) / 10 : null)
              : (lastAudioFrameTs ? Math.round(((Date.now() - lastAudioFrameTs) / 1000) * 10) / 10 : null),
            input_level: stats ? Number(stats.inputLevel ?? 0) : lastAudioLevelIn,
            output_level: stats ? Number(stats.outputLevel ?? 0) : null,
            mic_permission: diag?.permission ?? null,
            selected_mic: truncId(diag?.inputDeviceId),
            selected_speaker: truncId(diag?.outputDeviceId),
            audio_context_state: diag?.audioContextState ?? null,
            socket_state: diag ? Number(diag.socketState ?? -1) : null,
            input_fallback: diag?.inputFellBack === true,
            output_fallback: diag?.outputFellBack === true,
            output_unsupported: diag?.outputUnsupported === true,
            playing: diag?.playing === true,
            utterance_state: latestUtterance?.state ?? 'idle',
            utterance_id: Number(latestUtterance?.id ?? 0),
            vad_status: diag?.endpointing ?? null,
            emotion_confidence: latestEmotionState ? Number(latestEmotionState.confidence ?? 0) : null,
            emotion_features: latestEmotionState?.features_available ?? null,
            corr_completed: corrStats.completed,
            corr_matched: corrStats.matched,
            corr_ambiguous: corrStats.ambiguous,
            corr_expired: corrStats.expired,
            corr_duplicate: corrStats.duplicate,
            corr_text_only: corrStats.textOnly,
            corr_stale: corrStats.stale,
            corr_pending: [...utteranceLog.keys()].filter((id) => !consumedUtterances.has(id)).length,
            corr_last_status: corrStats.lastStatus,
          };
        })(),
        workers: {
          active_tasks: load<any[]>('tasks', []).filter((t) => t.status === 'RUNNING').length,
          queued: load<any[]>('tasks', []).filter((t) => t.status === 'QUEUED').length,
          subagents: 0,
        },
        tools: { available: 46, registered: 46 },
        memory_store: {
          items: memCount,
          vectors: { available: false, indexed: 0, model: null, reason: 'Vector index is not enabled in this version.' },
        },
        app: { version: '13.25.9', python: 'AURA runtime', uptime_s: Math.round((Date.now() - BOOT) / 1000), agent_rss_mb: 0 },
        secret_protection: 'os-keyring',
      },
    };
  }

/* memory — v13.23: the runtime store is the truth (bridge /records/memory →
   * MemoryManage). The page's local store era is over; legacy local items are
   * imported once (migrateLegacyMemories) and never written again. */
  if (p === '/v1/memory' && m === 'GET') {
    await migrateLegacyMemories();
    const r = await bridgeCall('GET', '/records/memory', { limit: 300 });
    if (r.status >= 300) return memErrRoute(r);
    const items = ((Array.isArray(r.data) ? r.data : []) as Rec[]).map(memToPage);
    const statsR = await bridgeCall('POST', '/records/memory/stats', {});
    const st = (statsR.status < 300 ? ((statsR.data ?? {}) as Rec) : {}) as Rec;
    const vector = st.enabled === true
      ? { available: true, indexed: Number(st.indexed ?? 0), model: String(st.model ?? ''), reason: '' }
      : { available: false, indexed: 0, reason: 'No embedding key is configured, so search matches keywords only.' };
    return { status: 200, data: { items, total: items.length, vector } };
  }
  if (p === '/v1/memory/search' && m === 'POST') {
    const query = String((body as Rec | undefined)?.query ?? '').trim();
    if (!query) return { status: 200, data: { results: [] } };
    const r = await bridgeCall('POST', '/records/memory/search', { query, limit: 40 });
    if (r.status >= 300) return memErrRoute(r);
    const results = ((Array.isArray(r.data) ? r.data : []) as Rec[]).map(memToPage);
    return { status: 200, data: { results } };
  }
  if (p === '/v1/memory' && m === 'POST') {
    const b = (body ?? {}) as Rec;
    const text = String(b.content ?? b.text ?? '').trim();
    if (!text) return { status: 422, data: { error: { code: 'E_SCHEMA_INVALID', message: 'Write something to remember first.' } } };
    const r = await bridgeCall('POST', '/records/memory', { text, kind: memKindFor(b.type ?? b.memory_type), confirm_memory: true });
    if (r.status >= 300) return memErrRoute(r);
    return { status: 200, data: { ok: true, id: String(((r.data ?? {}) as Rec).id ?? '') } };
  }
  if (p.startsWith('/v1/memory/') && m === 'PATCH') {
    const id = decodeURIComponent(p.slice('/v1/memory/'.length));
    const b = (body ?? {}) as Rec;
    const text = String(b.content ?? b.text ?? '').trim();
    if (!text) return { status: 422, data: { error: { code: 'E_SCHEMA_INVALID', message: 'Memory text is required.' } } };
    const payload: Rec = { text, confirm_memory: true };
    if (b.type ?? b.memory_type) payload.kind = memKindFor(b.type ?? b.memory_type);
    const r = await bridgeCall('PATCH', `/records/memory/${encodeURIComponent(id)}`, payload);
    if (r.status >= 300) return memErrRoute(r);
    return { status: 200, data: { ok: true } };
  }
  if (p.startsWith('/v1/memory/') && m === 'DELETE') {
    const id = decodeURIComponent(p.slice('/v1/memory/'.length));
    const r = await bridgeCall('DELETE', `/records/memory/${encodeURIComponent(id)}`, undefined, { 'X-Aura-Confirm': 'delete' });
    if (r.status >= 300) return memErrRoute(r);
    return { status: 200, data: { ok: true } };
  }
  if (p === '/v1/memory/clear' && m === 'POST') {
    await migrateLegacyMemories();
    const listed = await bridgeCall('GET', '/records/memory', { limit: 300 });
    if (listed.status >= 300) return memErrRoute(listed);
    let deleted = 0;
    for (const it of (Array.isArray(listed.data) ? listed.data : []) as Rec[]) {
      const r = await bridgeCall('DELETE', `/records/memory/${encodeURIComponent(String(it.id))}`, undefined, { 'X-Aura-Confirm': 'delete' });
      if (r.status < 300) deleted += 1;
    }
    save('memory', []);
    return { status: 200, data: { deleted } };
  }
if (p === '/v1/memory/reindex' && m === 'POST') {
    // v13.24 — a real reindex now: backfill missing vectors in the runtime
    // store (or an honest lexical-only report when no embedder is configured).
    await migrateLegacyMemories();
    const r = await bridgeCall('POST', '/records/memory/reindex', {});
    if (r.status >= 300) return memErrRoute(r);
    const st = (r.data ?? {}) as Rec;
    return { status: 200, data: { indexed: Number(st.indexed ?? 0), total: Number(st.total ?? 0), backfilled: Number(st.backfilled ?? 0), mode: String(st.mode ?? 'lexical') } };
  }
  if (p === '/v1/memory/export' && m === 'GET') {
    await migrateLegacyMemories();
    const r = await bridgeCall('GET', '/records/memory', { limit: 300 });
    if (r.status >= 300) return memErrRoute(r);
    const items = ((Array.isArray(r.data) ? r.data : []) as Rec[]).map(memToPage);
    return { status: 200, data: { items, exported_at: nowIso() } };
  }

  /* tasks + sub-agents — local list */
  if (p === '/v1/tasks' && m === 'GET') {
    // v13.0 — the Tasks page shows the runtime's OWN task records.
    const r = await bridgeCall('GET', '/records/tasks');
    const raw = (r.data ?? {}) as Rec;
    if (r.status >= 300) {
      return { status: r.status, data: { error: (raw.error as Rec) ?? { code: 'E_BRIDGE', message: 'The task list could not be read.' } } };
    }
    const list = Array.isArray(raw.tasks) ? (raw.tasks as Rec[]) : [];
    return { status: 200, data: { tasks: list.map(mapRuntimeTask), error: raw.error } };
  }
  if (p === '/v1/tasks' && m === 'POST') {
    // v13.0 — a new task goal is a REAL command through the same planner + gate.
    const goal = String((body as Rec | undefined)?.goal ?? '').trim();
    if (!goal) return { status: 422, data: { error: { code: 'E_SCHEMA_INVALID', message: 'Goal is required.' } } };
    const r = await bridgeCall('POST', '/chat', { content: goal, session_id: 'tasks' });
    const msg = (r.data ?? {}) as Rec;
    if (r.status >= 300) {
      const err = (msg.error ?? {}) as Rec;
      return { status: r.status, data: { error: { code: String(err.code ?? 'E_CHAT'), message: String(err.message ?? 'The task could not be run.') } } };
    }
    const listed = await bridgeCall('GET', '/records/tasks');
    const tasks = ((listed.data ?? {}) as Rec).tasks as Rec[] | undefined;
    const newest = Array.isArray(tasks) ? tasks[0] : undefined;
    eventCh.emit({ type: 'task.created', timestamp: nowIso(), payload: { goal } });
    return { status: 200, data: { task: newest ? mapRuntimeTask(newest) : { id: 'new', goal, status: 'COMPLETED', progress: { completed: 0, total: 0, verified: 0 }, steps: [], events: [], error_summary: null, parent_task_id: null, created_at: nowIso() } } };
  }
  if (p.startsWith('/v1/tasks/') && m === 'GET') {
    const id = p.slice('/v1/tasks/'.length);
    const r = await bridgeCall('GET', `/records/tasks/${encodeURIComponent(id)}`);
    const raw = (r.data ?? {}) as Rec;
    if (r.status >= 300 || !raw.task) {
      return { status: 404, data: { error: (raw.error as Rec) ?? { code: 'E_NOT_FOUND', message: 'Task not found.' } } };
    }
    const task = raw.task as Rec;
    const steps = Array.isArray(task.steps) ? (task.steps as Rec[]) : [];
    const events = Array.isArray(task.events) ? (task.events as Rec[]) : [];
    return { status: 200, data: {
      id: String(task.id ?? id), goal: String(task.goal ?? ''), status: String(task.state ?? '').toUpperCase(),
      steps: steps.map((s) => ({ id: s.id, status: s.status, title: s.title, tool_id: s.tool_id, output_summary: s.output_summary })),
      events: events.map((e) => ({ id: e.id, event_type: e.event_type, created_at: tsIso(e.created_at) })),
    } };
  }
  if (p.startsWith('/v1/tasks/') && m === 'POST') {
    const rest = p.slice('/v1/tasks/'.length);
    const [id, action] = rest.split('/');
    if (action === 'confirm' && pendingApprovalIds.has(String(id))) {
      // The Allow/Deny banner answers a runtime approval — forward the decision
      // to the policy engine (one yes runs exactly the payload that was shown).
      const r = await bridgeCall('POST', `/tasks/${encodeURIComponent(String(id))}/confirm`, body);
      pendingApprovalIds.delete(String(id));
      return { status: r.status, data: r.data };
    }
    if (action === 'cancel') {
      const r = await bridgeCall('POST', `/tasks/${encodeURIComponent(String(id))}/cancel`, {});
      return { status: r.status, data: r.status >= 300 ? r.data : { ok: true } };
    }
    if (action === 'pause' || action === 'resume') {
      return { status: 422, data: { error: { code: 'E_NOT_WIRED', message: 'Pausing and resuming a running task is not available in this version.' } } };
    }
    return { status: 404, data: { error: { code: 'E_NOT_FOUND', message: 'Unknown task action.' } } };
  }
  if (p === '/v1/subagents' && m === 'GET') return { status: 200, data: { agents: [] } };

  /* notes */
  if (p === '/v1/notes' && m === 'GET') return { status: 200, data: { notes: load('notes', []) } };
  if (p === '/v1/notes' && m === 'POST') {
    const body2 = String((body as Rec | undefined)?.body ?? '').trim();
    if (!body2) return { status: 422, data: { error: { code: 'E_SCHEMA_INVALID', message: 'Note text is required.' } } };
    const notes = load<any[]>('notes', []);
    notes.unshift({ id: uid(), body: body2, updated_at: nowIso() });
    save('notes', notes);
    return { status: 200, data: { ok: true } };
  }
  if (p.startsWith('/v1/notes/') && m === 'DELETE') {
    const id = p.slice('/v1/notes/'.length);
    save('notes', load<any[]>('notes', []).filter((n) => n.id !== id));
    return { status: 200, data: { ok: true } };
  }

  /* soul — v13.21: wired to the runtime store (SoulGet/SoulPut ops via the
     bridge /soul routes). The local-store era is over: what the page saves
     is what the planner prompt and the voice instruction actually use. */
  if (p === '/v1/soul' && m === 'GET') return bridgeCall('GET', '/soul');
  if (p === '/v1/soul' && m === 'PUT') return bridgeCall('PUT', '/soul', body);

  /* skills + tools — the real AURA verb registry */
  if (p === '/v1/skills' && m === 'GET') return { status: 200, data: { skills: load('skills', []) } };
  if (p === '/v1/tools' && m === 'GET') {
    const r = await bridgeCall('GET', '/registry');
    const body2 = (r.data ?? {}) as Rec;
    const list = Array.isArray(body2.tools) ? (body2.tools as Rec[]) : [];
    const voice = Array.isArray(body2.voice) ? (body2.voice as string[]) : [];
    return {
      status: 200,
      data: {
        tools: list.map((s: Rec) => ({
          id: String(s.verb ?? ''),
          verb: String(s.verb ?? ''),
          version: '1.0',
          risk_class: String(s.risk_class ?? ''),
          requires_approval: Boolean(s.requires_approval),
          verdict: String(s.verdict ?? ''),
          scope: String(s.scope ?? ''),
          category: String(s.category ?? 'Other'),
          description: String(s.description ?? ''),
          args: String(s.args ?? ''),
          voice: voice.includes(String(s.verb ?? '')),
          available: true,
        })),
        voice,
      },
    };
  }
  if (p === '/v1/skills' && m === 'POST') return { status: 422, data: { error: { code: 'E_NOT_WIRED', message: 'Skill registration is not available in this version.' } } };
  if (p.startsWith('/v1/skills/')) return { status: 404, data: { error: { code: 'E_NOT_WIRED', message: 'Skill management is not available in this version.' } } };

  /* v13.0 — device self-test: real read-only checks on THIS device */
  if (p === '/v1/diagnostics/selftest' && m === 'POST') {
    const r = await bridgeCall('POST', '/selftest', {});
    return { status: r.status, data: r.data };
  }

  /* headlines — honest empty state (v11.0: internet research is OpenRouter now) */
  if (p === '/v1/headlines' && m === 'GET') {
    const secrets = load<Rec>('secrets', {});
    return secrets.openrouter
      ? { status: 200, data: { configured: true, items: [] } }
      : { status: 200, data: { configured: false } };
  }

  /* media / computer / audio */
  // v13.12 — MEDIA LINK is real now: pass the panel's capture through to the
  // bridge route (ScreenPreview op → base64 image, file deleted server-side).
  if (p === '/v1/computer/screenshot' && m === 'POST') {
    return bridgeCall(m, p, body);
  }
  if (p === '/v1/audio/devices' && m === 'GET') {
    try {
      // v13.25.1 — before the mic permission was ever granted, WebView2
      // enumerates devices with EMPTY ids and labels, so the Settings picks
      // showed unnamed duplicates that could not be selected. Probe once
      // (open + immediately stop a mic stream) to unlock real ids/labels,
      // the same trick voice apps use; denial stays honest (available:false
      // with the reason) instead of a fake device list.
      const enumerate = () => navigator.mediaDevices.enumerateDevices();
      let devices = await enumerate();
      const named = (list: MediaDeviceInfo[]) => list.filter((d) => d.deviceId);
      // v13.25.2 — probe when EITHER kind is still unnamed: previously both
      // had to be empty, so a profile with mic ids but speaker ids missing
      // (or vice versa) kept an incomplete, unselectable list forever.
      if (!named(devices.filter((d) => d.kind === 'audioinput')).length
        || !named(devices.filter((d) => d.kind === 'audiooutput')).length) {
        try {
          const probe = await navigator.mediaDevices.getUserMedia({ audio: true });
          probe.getTracks().forEach((t) => t.stop());
          devices = await enumerate();
        } catch { /* denied — fall through to the honest unavailable below */ }
      }
      const pick = (kind: string, base: string) => {
        const usable = named(devices.filter((d) => d.kind === kind));
        return usable.map((d, i) => ({ id: d.deviceId, name: d.label || (i === 0 ? base : `${base} ${i + 1}`) }));
      };
      const inputs = pick('audioinput', 'Microphone');
      const outputs = pick('audiooutput', 'Speaker');
      if (!inputs.length && !outputs.length) {
        return { status: 200, data: { available: false, reason: 'No audio devices could be read — allow microphone access (press START AI once), then reopen this page.', inputs: [], outputs: [] } };
      }
      return { status: 200, data: { available: true, inputs, outputs } };
    } catch {
      return { status: 200, data: { available: false, reason: 'Audio device list is not available in this build.', inputs: [], outputs: [] } };
    }
  }

  /* logs + diagnostics */
  if (p === '/v1/logs' && m === 'GET') {
    const q2 = (params.get('q') ?? '').toLowerCase();
    const level = (params.get('level') ?? '').toUpperCase();
    let rows = logRing.slice(-Number(params.get('limit') ?? 200)).reverse();
    if (q2) rows = rows.filter((r) => (r.component + ' ' + r.msg).toLowerCase().includes(q2));
    if (level) rows = rows.filter((r) => r.level === level);
    return { status: 200, data: { logs: rows } };
  }
  if (p === '/v1/diagnostics/preview' && m === 'POST') {
    return { status: 200, data: { note: 'Redacted diagnostics export is not available in this version.', agent: snap(), logs: logRing.slice(-50) } };
  }
  if (p === '/v1/diagnostics/export' && m === 'POST') {
    return { status: 200, data: { path: 'Diagnostics export is not available in this version.' } };
  }

  /* visual hub */
  if (p === '/v1/visual/latest' && m === 'GET') return { status: 200, data: { visual: load('visual', null) } };

  /* v13.25 — Emotion & empathy: page paths forward to the bridge records
     routes (Settings toggle mirror, voice-state read, voice hook). */
  if (p.startsWith('/records/emotion/') || p.startsWith('/v1/emotion/')) {
    const target = p.startsWith('/v1/emotion/') ? '/records/emotion/' + p.slice('/v1/emotion/'.length) : p;
    const r = await bridgeCall(m, target, body ?? {});
    return r as { status: number; data: any };
  }
  return { status: 404, data: { error: { code: 'E_NOT_FOUND', message: `No route for ${m} ${p}` } } };
}

/* ── window + shell ────────────────────────────────────────────────── */
/** Map raw engine errors to short actionable guidance. */
/** v13.8 field autopsy: the old matchers fired on generic substrings ("token",
 *  "api key", "provider", "runtime", "consent") and REWROTE honest runtime
 *  errors into wrong instructions — an "OpenRouter API key is not set
 *  (Settings → Providers → OpenRouter)" error became "No GEMINI API key is
 *  set — add it in Settings → Voice". Only exact error codes / exact phrases are
 *  recognised now; anything else passes through UNCHANGED (the runtime's own
 *  message is always more truthful than a guess made here). */
export function mapErr(raw: string): { message: string; settings_link?: string } {
  const s = String(raw ?? '');
  const low = s.toLowerCase();
  if (low.includes('allow cloud voice') || low.includes('cloud voice'))
    return { message: '⚠️ Turn on "Enable voice" in Settings → Voice first, then press START AI.', settings_link: 'voice' };
  if (low.includes('e_config_missing') || low.includes('add a gemini') || low.includes('gemini api key is not set'))
    return { message: '⚠️ No Gemini API key is set — add it in Settings → Voice, then press START AI.', settings_link: 'voice' };
  if (low.includes('e_live_token')) {
    // v13.22.2: the mint error now carries Google's HTTP status / transport
    // kind — separate "key rejected" from "network unreachable" instead of
    // blaming the key for both (field voice loop, 2026-12-25).
    if (low.includes('http 401') || low.includes('http 403'))
      return { message: '⚠️ Google rejected the saved Gemini key — check the key in Settings → Voice.', settings_link: 'voice' };
    if (low.includes('network'))
      return { message: '⚠️ Could not reach Google to start voice — check the internet (and any VPN/proxy), then press START AI again.', settings_link: 'voice' };
    return { message: '⚠️ The saved Gemini key could not mint a token — fix the key in Settings.', settings_link: 'voice' };
  }
  if (low.includes('e_provider_unavailable'))
    return { message: '⚠️ No AI provider is configured yet — add your Gemini key in Settings → Providers.', settings_link: 'providers' };
  if (low.includes('e_runtime_down'))
    return { message: '⚠️ The AURA engine is starting or stopping — try again in 10 seconds, or close and reopen the app.', settings_link: undefined };
  if (low.includes('e_bridge'))
    return { message: '⚠️ The app could not reach the AURA engine — try again in a few seconds.', settings_link: undefined };
  return { message: s };
}

function tauriInvoke(): ((cmd: string, args?: Rec) => Promise<unknown>) | null {
  const g = globalThis as { __TAURI__?: { core?: { invoke?: Function } } };
  return (g.__TAURI__?.core?.invoke as ((c: string, a?: Rec) => Promise<unknown>) | undefined) ?? null;
}

function tauriWindow(): unknown | null {
  const g = globalThis as { __TAURI__?: { window?: { getCurrentWindow?: Function } } };
  try {
    const fn = g.__TAURI__?.window?.getCurrentWindow;
    if (fn) return fn();
  } catch { /* fall through */ }
  return null;
}

type WinApi = { minimize(): Promise<void>; toggleMaximize(): Promise<void>; isMaximized(): Promise<boolean>; close(): Promise<void> };

/** Three independent paths to the window API — a field bug killed the controls
 *  when only one path was tried and the failure was swallowed silently.
 *  1. withGlobalTauri module   2. bundled static import (the mechanism the voice
 *  engine uses in production)   3. raw `plugin:window|*` over the proven ipc pipe. */
function tauriWindowApi(): WinApi | null {
  const viaGlobal = tauriWindow() as WinApi | null;
  if (viaGlobal && typeof viaGlobal.minimize === 'function') return viaGlobal;
  try {
    const w = getCurrentWindow() as WinApi;
    if (w && typeof w.minimize === 'function') return w;
  } catch { /* path 2 unavailable in this host */ }
  return null;
}

async function rawWindowCommand(action: 'minimize' | 'maximize' | 'close'): Promise<boolean> {
  const invoke = tauriInvoke();
  if (!invoke) return false;
  const arg = { label: 'main' };
  if (action === 'minimize') { await invoke('plugin:window|minimize', arg); return true; }
  if (action === 'close') { await invoke('plugin:window|close', arg); return true; }
  try { await invoke('plugin:window|toggle_maximize', arg); }
  catch { await invoke('plugin:window|internal_toggle_maximize', arg); }
  return true;
}

async function win(action: 'minimize' | 'maximize' | 'close' | 'drag'): Promise<boolean | null> {
  // Path 0 — our own app commands. App commands are always allowed (they are
  // not ACL-gated) and Tauri injects the CALLING window: no label guessing,
  // no plugin-permission names. This is the path that must work in a field build.
  const invoke = tauriInvoke();
  if (invoke) {
    try {
      if (action === 'drag') { await invoke('begin_window_drag', {}); return true; }
      await invoke('window_control', { action });
      return true;
    } catch (e) {
      logLine('WARN', 'window', `window_control(${action}) failed: ${String(e)} — trying fallbacks`);
    }
  }
  try {
    const w = tauriWindowApi();
    if (w) {
      if (action === 'minimize') await w.minimize();
      else if (action === 'maximize') { await w.toggleMaximize(); const max = await w.isMaximized(); winStateCh.emit({ maximized: max }); }
      else if (action === 'close') await w.close();
      else if (action === 'drag') { await (w as unknown as { startDragging(): Promise<void> }).startDragging(); }
      return true;
    }
    if (action !== 'drag' && await rawWindowCommand(action)) return true;
    throw new Error('no Tauri window api');
  } catch (e) {
    logLine('WARN', 'window', `win(${action}) failed: ${String(e)}`);
    if (action !== 'drag') toast(`Window control failed (${action}): ${String(e)}`, true); // visible — never silent again
    return null;
  }
}

/* ── install ───────────────────────────────────────────────────────── */
export function installGen1Bridge(): void {
  if ((window as unknown as { aura?: AuraBridge }).aura) return;
  const b: AuraBridge = {
    api,
    onEvent: (cb) => eventCh.on(cb),
    onService: (cb) => serviceCh.on(cb),
    onWinState: (cb) => winStateCh.on(cb),
    onEmergencyStop: (cb) => emergencyCh.on(() => cb()),
    onShortcut: (cb) => shortcutCh.on(cb),
    win,
    openDataFolder: async () => 'AURA data folder (per-user)',
    openExternal: async (u: string) => { try { window.open(u, '_blank', 'noopener'); return true; } catch { return false; } },
    saveJson: async (name: string, d: unknown) => {
      try {
        const blob = new Blob([JSON.stringify(d, null, 2)], { type: 'application/json' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = name;
        a.click();
        URL.revokeObjectURL(a.href);
        return name;
      } catch { return null; }
    },
    info: async () => ({
      service: 'ready',
      version: '13.25.9', platform: navigator.platform || 'windows',
      packaged: Boolean((globalThis as { __TAURI__?: unknown }).__TAURI__),
      shell: 'Tauri 2 (WebView2)',
    }),
    restartService: async () => {
      // v9.8 — single-flight: the field log showed two runtimes starting
      // back-to-back (double spawn) and fighting over the pipe. Overlapping
      // restart requests share ONE restart instead of spawning a second runtime.
      if (restartInFlight) return restartInFlight;
      const run = async () => {
        const invoke = tauriInvoke();
        try {
          if (invoke) await invoke('sidecar_restart');
          logLine('INFO', 'service', 'runtime restarted');
          serviceCh.emit({ state: 'ready', detail: null });
        } catch (e) {
          logLine('WARN', 'service', `restart failed: ${String(e)}`);
          serviceCh.emit({ state: 'crashed', detail: 'The AURA engine could not be restarted — close and reopen the app.' });
        } finally {
          restartInFlight = null;
        }
      };
      restartInFlight = run();
      return restartInFlight;
    },
  };
  (window as unknown as { aura?: AuraBridge }).aura = b;
  wireVoice();
  wireEvents();
  void syncVoiceConsent();
  void syncMemoryPrefs();
  logLine('INFO', 'service', 'AURA bridge ready');
  serviceCh.emit({ state: 'ready', detail: null });
  emitHello();
}

export function __agentState(): AgentState { return agentState; }
export function __emergency(): void { emergencyCh.emit(); }
