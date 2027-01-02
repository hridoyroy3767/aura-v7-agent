/**
 * VoiceEngine — the real voice stack behind the voice UI.
 *
 * The reference shell drove voice through /voice/start|stop|mute|ptt. In their
 * Electron build the Web Speech API served that; inside our WebView2 it never
 * fires (no Google speech key). So this hidden component bridges those same
 * commands onto AURA's own Gemini Live engine (features/voice/use-live-voice):
 * a one-use keyring token from Rust (create_gemini_live_token — the key never
 * leaves the backend), a direct Live socket, and gapless playback. Every live
 * fact flows back into the bridge voice stream, which the shell's VoiceControl
 * and Orb already render.
 */
import { useEffect, useRef } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { useLiveVoice, type LiveEvent } from '../features/voice/use-live-voice';

const deviceLocalTime = (): string => {
  // v13.26.3 — device-timezone stamp for the voice mint (Asia/Dhaka on the
  // user's PC), so spoken date/time answers use local time, not UTC.
  const d = new Date();
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "local timezone";
  const off = -d.getTimezoneOffset();
  const sign = off >= 0 ? "+" : "-";
  const abs = Math.abs(off);
  const hh = String(Math.floor(abs / 60)).padStart(2, "0");
  const mm = String(abs % 60).padStart(2, "0");
  const when = new Intl.DateTimeFormat("en-GB", {
    weekday: "long", day: "numeric", month: "long", year: "numeric",
    hour: "numeric", minute: "2-digit",
  }).format(d);
  return `${when} (${tz}, UTC${sign}${hh}:${mm})`;
};
import { emit, emitVoiceAudioStats, emitVoiceLevel, subscribe } from './events';
import { emitPcAction, emotionPromptForVoice, handleApi, reportVoiceState, soulPromptForVoice } from './backend';
import { readLiveVoiceSettings } from './voiceSettings';
import { registerVoiceApproval } from './voice-approvals';
import { feedVoiceTranscript, finalizeVoiceTranscripts, resetVoiceTranscripts } from './transcripts';

/** v13.25.2 — the emotion block inside the session instruction is wrapped in
    markers so per-turn updates can strip/replace it exactly (contextUpdate
    REPLACES the whole instruction; without markers, hints would accumulate). */
const GUIDANCE_OPEN = '<emotion-guidance>';
const GUIDANCE_CLOSE = '</emotion-guidance>';

export function stripGuidanceBlock(text: string): string {
  const open = text.indexOf(GUIDANCE_OPEN);
  if (open < 0) return text.trimEnd();
  const close = text.indexOf(GUIDANCE_CLOSE, open);
  if (close < 0) return text.slice(0, open).trimEnd();
  const before = text.slice(0, open).replace(/\n\n$/, '');
  const after = text.slice(close + GUIDANCE_CLOSE.length).replace(/^\n\n/, '');
  return (before + (before && after ? '\n\n' : '') + after).trimEnd();
}

export function withGuidanceBlock(base: string, guidance: string): string {
  const cleanBase = stripGuidanceBlock(base);
  const block = guidance.trim() ? `${GUIDANCE_OPEN}\n${guidance.trim()}\n${GUIDANCE_CLOSE}` : '';
  return block ? `${cleanBase}\n\n${block}` : cleanBase;
}

/** v13.25.3 — model capability REGISTRY for mid-session contextUpdate,
 *  replacing the old broad regex. Each entry names its evidence basis;
 *  UNKNOWN models default to NO (startup hint only) — a wrong guess here
 *  would either silently drop updates or send a message the model rejects.
 *  Basis: official Gemini Live docs fetched 2026-12-20 — contextUpdate is
 *  documented for Gemini 3.8 Live / 4 Live / Live 1 over
 *  BidiGenerateContent; 2.5/3.1 document only the (2.5-only) clientContent
 *  system-role path, which 3.8+ explicitly rejects. */
export const CONTEXT_UPDATE_REGISTRY: Array<{ idPrefix: string; supports: boolean; basis: string }> = [
  { idPrefix: 'gemini-3.8-live', supports: true, basis: 'official docs 2026-12-20 (BidiGenerateContentContextUpdate)' },
  { idPrefix: 'gemini-4-live', supports: true, basis: 'official docs 2026-12-20 (BidiGenerateContentContextUpdate)' },
  { idPrefix: 'gemini-live-1', supports: true, basis: 'official docs 2026-12-20 (BidiGenerateContentContextUpdate)' },
  { idPrefix: 'gemini-2.5', supports: false, basis: 'official docs 2026-12-20 (no contextUpdate; 2.5-only clientContent path)' },
  { idPrefix: 'gemini-3.1', supports: false, basis: 'official docs 2026-12-20 (no contextUpdate documented)' },
];

/** The app's default model (shim prefs) — used when no model id is known. */
export const DEFAULT_LIVE_MODEL = 'gemini-3.8-live';

export function modelSupportsContextUpdate(modelId: string | undefined): boolean {
  const raw = (modelId ?? '').trim().toLowerCase().replace(/^models\//, '');
  const id = raw || DEFAULT_LIVE_MODEL;
  const entry = CONTEXT_UPDATE_REGISTRY.find((e) => id === e.idPrefix || id.startsWith(`${e.idPrefix}-`));
  return entry ? entry.supports : false;   // unknown → startup hint only
}

interface NativeVoiceToken {
  token: string;
  model: string;
  setup: Record<string, unknown>;
  websocketUrl: string;
}

/** v13.1 — what one Live event means for the UI. Pure and exported so the
 *  captions are unit-testable. The live transcript captions ("Heard: …" /
 *  "Speaking: …") follow the Web Speech API's interim-results idea (one of the
 *  sources the user asked AURA to study): while you speak — in Bangla or
 *  English — you SEE your own words being understood in real time. */
export function describeVoiceEvent(event: LiveEvent): {
  patch: Partial<Parameters<typeof reportVoiceState>[0]>;
} | null {
  const serverContent = event.serverContent;
  const caption = (prefix: string, text: string) => `${prefix}: “${text.trim().slice(0, 140)}”`;
  // v13.25.2 — this mapper NEVER invents audio levels. The connected /
  // heard / speaking branches used to attach fixed [0.15|0.4|0.5, …] levels
  // that the status page and emotion features then consumed as if they were
  // microphone measurements. Levels now come ONLY from app.audio.measured
  // (real PCM RMS in the engine) — see onEvent below.
  if (event.type === 'app.connected') {
    return { patch: { running: true, muted: false, detail: 'Listening.', state: 'listening' } };
  } else if (event.type === 'app.stopping') {
    return { patch: { detail: 'Stopping…', state: 'connecting' } };
  } else if (event.type === 'app.reconnecting') {
    // v13.26.40 VOICE-01 — honest supervisor states: early attempts are a
    // brief "reconnecting"; after several failed tries the truthful
    // caption is "network unavailable — still trying" (the supervisor
    // keeps retrying until STOP AI; it never silently dies).
    const attempt = typeof event.attempt === 'number' ? event.attempt : 1;
    const detail = attempt >= 5
      ? `Network unavailable — still trying to reconnect (attempt ${attempt}). Press STOP AI to end.`
      : `Connection lost — reconnecting automatically (attempt ${attempt})…`;
    return { patch: { detail, state: 'connecting' } };
  } else if (event.type === 'app.reconnected') {
    return { patch: { detail: 'Reconnected — listening.', state: 'listening' } };
  } else if (event.type === 'app.speaker') {
    // v13.26.42 AUTH-01/02 — the gate dropped an utterance. Detail-only
    // patch: the session stays running/listening either way.
    const verdict = typeof event.verdict === 'string' ? event.verdict : 'unknown';
    const detail = verdict === 'grey'
      ? 'That did not sound like you — please say it again.'
      : verdict === 'unavailable'
        ? 'Voice check unavailable — that audio was not sent.'
        : 'Another voice was heard — ignored. Only your enrolled voice works.';
    return { patch: { detail } };
  } else if (event.type === 'app.closed') {
    return { patch: { running: false, muted: false, detail: 'Voice is off.', state: 'off' } };
  } else if (event.type === 'app.error') {
    const message = event.error?.message ?? 'Voice request failed.';
    return { patch: { running: false, detail: `Voice: ${message}`, state: 'error' } };
  } else if (event.type === 'app.playback.blocked') {
    return { patch: { detail: 'Tap the microphone, then tap once to allow audio.', state: 'error' } };
  } else if (event.type === 'app.playback.finish') {
    return { patch: { detail: 'Listening.', state: 'listening' } };
  } else if (serverContent?.interrupted) {
    return { patch: { detail: 'Interrupted — listening.', state: 'listening' } };
  } else if (serverContent?.outputTranscription?.text || serverContent?.modelTurn?.parts) {
    const spoken = serverContent?.outputTranscription?.text;
    return {
      patch: { detail: spoken ? caption('Speaking', spoken) : 'Speaking.', state: 'speaking' },
    };
  } else if (serverContent?.inputTranscription?.text) {
    return {
      patch: { detail: caption('Heard', serverContent.inputTranscription.text), state: 'listening' },
    };
  } else if (event.type === 'toolCall') {
    return { patch: { detail: 'Working on it…', state: 'thinking' } };
  }
  return null;
}

/** v13.11 — a spoken R2 (screen verb) comes back `pending_approval` from the
 *  runtime: show the SAME Allow/Deny banner as typed chat, wait for the human,
 *  and hand the REAL result back to the voice model so it narrates what
 *  actually happened. Non-pending replies pass straight through. Exported for
 *  unit tests. */
export async function awaitVoiceApproval(result: unknown): Promise<unknown> {
  const r = result as {
    pending_approval?: boolean;
    approvals?: Array<{ approval_id: string; verb: string; args: Record<string, unknown>; risk_class?: string }>;
  } | null;
  if (!r || r.pending_approval !== true || !Array.isArray(r.approvals) || !r.approvals[0]) {
    return result;
  }
  const ap = r.approvals[0];
  const argsText = JSON.stringify(ap.args ?? {});
  const question = `AURA wants to run ${ap.verb} with ${argsText} (risk ${ap.risk_class ?? 'R2'}). Allow or deny?`;
  // register BEFORE emitting: an impossibly fast click must never resolve
  // into the void and leave the model hanging for the full timeout.
  const waiting = registerVoiceApproval(ap.approval_id);
  emit('events', { type: 'task.confirmation', payload: { task_id: ap.approval_id, question } });
  const final = await waiting;
  const err = (final as { error?: { code?: string } })?.error;
  if (err?.code === 'E_TIMEOUT') {
    // Nobody answered: cancel the parked action so a late click can never
    // fire it after the model already said nothing happened.
    try {
      await invoke('ipc_call', { op: 'ConfirmResult', payload: { approval_id: ap.approval_id, decision: 'deny' } });
    } catch {
      /* the runtime may have expired it already — the honest timeout stands */
    }
  }
  return final;
}

export function VoiceEngine() {
  // v13.25.2 — per-turn instruction bookkeeping (base = setup text minus the
  // guidance block; lastSent = last full instruction actually pushed).
  // (Declared before the hook so its remint closure can refresh them.)
  const baseInstructionRef = useRef('');
  const lastInstructionRef = useRef('');
  const busyRef = useRef(false);
  // v13.25.7 — voice-start phase marks (requested → prep → mint); the engine
  // adds mic/socket/setup marks. Shown once in the connected detail so the
  // SAT-LINK feed carries a truthful start-time breakdown.
  const startMarksRef = useRef<{ requestedAt: number; prepMs: number; mintMs: number } | null>(null);
  // v13.25.13 — the exact mint args of the live session, for reconnects.
  const mintArgsRef = useRef<{ voice: string | null; model: string | null; vadSensitivity: 'low' | 'medium' | 'high' | null } | null>(null);
  const voice = useLiveVoice({
    invokeTool: async (verb, args) => {
      const result = await invoke('ipc_call', { op: 'ToolInvoke', payload: { verb, args } });
      // v13.26.15 — the PC overlay watches voice-driven actions too.
      emitPcAction(verb, (result as { data?: unknown } | null)?.data ?? result);
      return await awaitVoiceApproval(result);
    },
    // v13.25.13 — reconnect mint: a NEW one-use token (tokens are
    // single-use); the resumption handle rides inside the locked setup so
    // Google restores the conversation with context intact instead of a
    // fresh greeting. Soul/guidance ride along for the fresh-session
    // fallback; a resumed session keeps its server-side instruction.
    remint: async (handle) => {
      const mintArgs = mintArgsRef.current ?? { voice: null, model: null, vadSensitivity: null };
      const [soulPrompt, emotionPrompt] = await Promise.all([
        soulPromptForVoice().catch(() => ''),
        emotionPromptForVoice().catch(() => ''),
      ]);
      const guidanceBlock = emotionPrompt.trim()
        ? `${GUIDANCE_OPEN}\n${emotionPrompt.trim()}\n${GUIDANCE_CLOSE}` : '';
      const fullSoul = [soulPrompt, guidanceBlock]
        .filter((x) => typeof x === 'string' && x.trim().length > 0).join('\n\n');
      const mint = (soul: string | null) => invoke<NativeVoiceToken>('create_gemini_live_token',
        { ...mintArgs, soul, resumeHandle: handle });
      let session: NativeVoiceToken;
      try { session = await mint(fullSoul || null); } catch { session = await mint(null); }
      const setupText = ((session.setup?.systemInstruction as { parts?: Array<{ text?: unknown }> } | undefined)
        ?.parts?.[0]?.text);
      if (typeof setupText === 'string') {
        baseInstructionRef.current = stripGuidanceBlock(setupText);
        lastInstructionRef.current = setupText;
      }
      const endpoint = new URL(session.websocketUrl);
      endpoint.searchParams.set('access_token', session.token);
      return { url: endpoint.href, setup: session.setup };
    },
    onEvent(event: LiveEvent) {
      // v13.25.2 — REAL measured levels only: forward the engine's measured
      // input/output levels to the orb (emitVoiceLevel) and the full stats
      // frame to the shim (status counters + emotion features + diagnostics).
      if (event.type === 'app.audio.measured') {
        const measured = event as LiveEvent & Record<string, unknown>;
        const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : 0);
        emitVoiceLevel(num(measured.inputLevel), num(measured.outputLevel));
        emitVoiceAudioStats({
          inputLevel: num(measured.inputLevel),
          outputLevel: num(measured.outputLevel),
          micFrames: num(measured.micFrames),
          lastMicFrameTs: num(measured.lastMicFrameTs),
          voiceActive: measured.voiceActive === true,
          rms: num(measured.rms),
          peak: num(measured.peak),
          turn: measured.turn ?? null,
          utterance: measured.utterance ?? null,
          completedUtterances: measured.completedUtterances ?? [],
          diagnostics: measured.diagnostics ?? null,
        });
        return;
      }
      if (event.type === 'app.device.changed') {
        reportVoiceState({ detail: 'Audio devices changed — your selection applies the next time you press START AI.' });
        return;
      }
      // v13.12 — dual-side live transcription: every Live event first feeds the
      // Transcript Manager (partials → chat draft / streaming bubble; the turn
      // boundary finalizes both sides exactly once). A fresh session resets it.
      if (event.type === 'app.device.fallback') {
        // v13.25.2 — input AND output fallbacks are visible in the pill; the
        // diagnostics flags ride the measured-audio frames for System Status.
        reportVoiceState({ detail:
          event.reason === 'output-device-unsupported'
            ? 'Selected speaker routing is not supported here — AURA plays through the system default speaker.'
            : event.reason === 'output-device-failed'
              ? 'Selected speaker was not found — AURA plays through the system default speaker.'
              : 'The selected microphone was not found — using the system default mic this session.' });
      }
      if (event.type === 'app.connected') resetVoiceTranscripts();
      feedVoiceTranscript(event);
      // v13.25.14: a reconnect (v13.25.13 supervisor) breaks the socket
      // mid-turn just like a close does — land the in-flight partials as
      // final exactly once instead of carrying stale buffers (and a stale
      // streaming bubble) into the resumed session.
      if (event.type === 'app.closed' || event.type === 'app.reconnecting') finalizeVoiceTranscripts(true);
      const described = describeVoiceEvent(event);
      if (!described) return;
      reportVoiceState(described.patch);
      // v13.25.7 — one truthful timing line per voice start (prep/mint from
      // here, mic/socket/setup offsets from the engine's app.connected).
      if (event.type === 'app.connected') {
        const marks = startMarksRef.current;
        const t = (event as { timings?: { totalMs?: number; micMs?: number | null; connectMs?: number | null; setupMs?: number } }).timings;
        if (marks && t) {
          const sec = (ms: number) => `${(ms / 1000).toFixed(1)}s`;
          const total = Math.round(performance.now() - marks.requestedAt);
          reportVoiceState({ running: true, muted: false, state: 'listening',
            detail: `Listening. Voice start ${sec(total)} — prep ${sec(marks.prepMs)}, mint ${sec(marks.mintMs)}, mic ${t.micMs != null ? sec(t.micMs) : '?'}, socket ${t.connectMs != null ? sec(t.connectMs) : '?'}, setup ${t.setupMs != null ? sec(t.setupMs) : '?'}.` });
        }
      }
    },
  });

  // start/stop/setMuted are stable callbacks and audioRef is stable, so one
  // subscription serves every render without re-binding.
  const { start, stop, setMuted, interrupt, updateEmotionInstruction, audioRef } = voice;
  useEffect(() => {
    const offCmd = subscribe('voice:cmd', (frame) => {
      let cmd: { action?: string; muted?: boolean; held?: boolean } = {};
      try { cmd = JSON.parse(frame.data) as typeof cmd; } catch { return; }
      if (cmd.action === 'start') {
        if (busyRef.current) return;
        busyRef.current = true;
        void (async () => {
          const requestedAt = performance.now();
          try {
            // v10.0/v13.3/v13.25.1 — the live-session settings (voice name,
            // model, mic/speaker picks, VAD sensitivity, barge-in) come from
            // the one parser in voiceSettings.ts; before v13.25.1 only the
            // name + model were read and the rest of the Voice section was
            // display-only.
            const liveSettings = readLiveVoiceSettings(localStorage.getItem('aura.gen1.v1'));
            // v13.26.13 FIELD FIX (voice audit): the Enable-voice toggle was
            // saved but this manual START path never read it — the mic opened
            // anyway (only auto-connect-on-send checked). Explicit OFF now
            // stops here with a plain reason; absent = allowed (old configs).
            if (!liveSettings.enabled) {
              reportVoiceState({
                running: false,
                state: 'off',
                detail: 'Voice is turned off (Settings → Voice → Enable voice). Turn it on there, then press START AI again. Typing and chat still work.',
              });
              return;
            }
            const voiceName = liveSettings.voiceName;
            const liveModel = liveSettings.modelId;
            // v13.21 — the Soul joins the Live instruction (rendered by
            // Python, sanitized + capped in Rust); '' keeps the built-in only.
            // v13.22.1 FIELD FIX (2026-12-25 voice-start loop): if the mint
            // rejects a session carrying the Soul, retry ONCE without it —
            // the Soul must never be able to take voice down with it. A
            // second failure surfaces the no-Soul error (the cleaner signal).
            // v13.25.7 — Soul + emotion prep are independent IPCs: run them
            // concurrently instead of serializing two round trips.
            const prepStartedAt = performance.now();
            const [soulPrompt, emotionPrompt] = await Promise.all([
              soulPromptForVoice(), emotionPromptForVoice(),
            ]);
            // v13.25 — the last voice turn's emotion steering (delivery +
            // tone hint) rides after the Soul. Best-effort '': a feelings
            // read must never delay or break the microphone. Rust caps
            // the merged text at 2000 chars, so a very long Soul simply
            // crowds the steering out — the Soul wins, voice still works.
            const prepMs = Math.round(performance.now() - prepStartedAt);
            // v13.25.2 — wrapped in markers so per-turn contextUpdates can
            // strip/replace exactly this block (see withGuidanceBlock).
            const guidanceBlock = emotionPrompt.trim()
              ? `${GUIDANCE_OPEN}\n${emotionPrompt.trim()}\n${GUIDANCE_CLOSE}` : '';
            const fullSoul = [soulPrompt, guidanceBlock]
              .filter((x) => typeof x === 'string' && x.trim().length > 0).join('\n\n');
            let session: NativeVoiceToken;
            let soulDropped = false;
            // v13.25.1 — vadSensitivity rides the mint so Rust stamps the
            // matching realtimeInputConfig into the locked setup (the same
            // setup object the token was minted with — no client-side drift).
            const mintArgs = {
              voice: voiceName ?? null, model: liveModel ?? null,
              vadSensitivity: liveSettings.vadSensitivity,
              localTime: deviceLocalTime(),
            };
            mintArgsRef.current = mintArgs;
            const mintStartedAt = performance.now();
            try {
              session = await invoke<NativeVoiceToken>('create_gemini_live_token',
                { ...mintArgs, soul: fullSoul || null, resumeHandle: null });
            } catch (e) {
              if (!fullSoul) throw e;
              soulDropped = true;
              session = await invoke<NativeVoiceToken>('create_gemini_live_token',
                { ...mintArgs, soul: null, resumeHandle: null });
            }
            startMarksRef.current = { requestedAt, prepMs, mintMs: Math.round(performance.now() - mintStartedAt) };
            // v13.25.2 — capture the instruction exactly as minted (Rust
            // merged base + Soul + guidance into one part). Per-turn updates
            // rebuild from this base: strip guidance, append the new block.
            const setupText = ((session.setup?.systemInstruction as { parts?: Array<{ text?: unknown }> } | undefined)
              ?.parts?.[0]?.text);
            baseInstructionRef.current = typeof setupText === 'string' ? stripGuidanceBlock(setupText) : '';
            lastInstructionRef.current = typeof setupText === 'string' ? setupText : '';
            const endpoint = new URL(session.websocketUrl);
            endpoint.searchParams.set('access_token', session.token);
            // v13.26.42 AUTH-01/02 — arm the speaker gate ONLY when a
            // voiceprint is enrolled (checking costs one local call;
            // failure here means the backend is unreachable anyway).
            // Enrolled: utterances are buffered + verified on-device and
            // only the owner's audio reaches Gemini. Not enrolled:
            // streaming is byte-identical to before.
            let speakerGate = false;
            let verifyUtterance: ((audioB64: string) => Promise<{ verdict: string; score: number | null }>) | undefined;
            const armGate = () => {
              speakerGate = true;
              verifyUtterance = async (audioB64: string) => {
                try {
                  const r = await handleApi('POST', '/voice/verify', JSON.stringify({ audio: audioB64 }));
                  const d = r.body as { verdict?: string; score?: number | null };
                  return { verdict: d?.verdict ?? 'unavailable', score: d?.score ?? null };
                } catch { return { verdict: 'unavailable', score: null }; }
              };
            };
            try {
              const prof = await handleApi('POST', '/voice/profile', JSON.stringify({ action: 'status' }));
              const st = prof.body as { enrolled?: boolean; profile_corrupt?: boolean };
              // v13.26.46 audit BUG-01: a damaged voiceprint must ALSO arm
              // the gate (backend replies "profile_unavailable" → dropped,
              // fail-closed) — never fall through to open streaming.
              if (st?.enrolled === true || st?.profile_corrupt === true) armGate();
            } catch {
              // Profile check failed. The session token was just minted by
              // this same backend, so this is transient — fail CLOSED and
              // arm the gate instead of streaming open: the backend verdict
              // stays authoritative (truly unenrolled → "not_enrolled"
              // streams, corrupt profile → dropped).
              armGate();
            }
            start({ url: endpoint.href, direct: true, setup: session.setup, muted: false,
              inputDeviceId: liveSettings.inputDeviceId,
              outputDeviceId: liveSettings.outputDeviceId,
              allowInterruption: liveSettings.allowInterruption,
              supportsContextUpdate: modelSupportsContextUpdate(liveSettings.modelId),
              speakerGate, verifyUtterance });
            if (soulDropped) {
              reportVoiceState({
                detail: 'Voice connected without Soul — the token mint rejected it once (session started anyway).',
              });
            }
          } catch (e) {
            // v13.8 field autopsy: the real reason (key missing, network,
            // consent refused) used to be swallowed by a generic sentence.
            const reason = (e instanceof Error ? e.message : String(e ?? '')).trim().slice(0, 900); // v13.25.6: full Google reason (was clipped mid-message at 220)
            reportVoiceState({
              running: false,
              detail: reason
                ? `Gemini Live could not start — ${reason}`
                : 'Gemini Live could not start — check the Gemini key and cloud-voice consent.',
              state: 'error',
            });
          } finally {
            busyRef.current = false;
          }
        })();
      } else if (cmd.action === 'stop') {
        stop();
      } else if (cmd.action === 'mute') {
        setMuted(Boolean(cmd.muted));
      } else if (cmd.action === 'ptt') {
        setMuted(!cmd.held);
      } else if (cmd.action === 'interrupt') {
        // v13.25.1 — explicit barge-in: actually CUT playback now (before it
        // only unmuted) and keep the session listening. This is the user
        // pressing interrupt — it beats the allowInterruption toggle, which
        // only governs the SERVER-initiated interrupt.
        interrupt();
        setMuted(false);
      }
    });
    // v13.25.2 — per-turn emotion guidance: the shim analyzes each final user
    // turn (real measured features + transcript) and emits emotionHint; push
    // the rebuilt instruction into the LIVE session via contextUpdate
    // (docs-supported on 3.8/4/Live-1; engine gates socket + model + dedupe).
    const offHint = subscribe('voice', (frame) => {
      let data: { type?: string; text?: unknown } = {};
      try { data = JSON.parse(frame.data) as typeof data; } catch { return; }
      if (data.type !== 'emotionHint') return;
      const base = baseInstructionRef.current;
      if (!base) return;   // no live session instruction captured — startup hint already applied
      const guidance = typeof data.text === 'string' ? data.text : '';
      const next = withGuidanceBlock(base, guidance);
      if (next === lastInstructionRef.current) return;
      // v13.25.3 — commit the dedupe ref ONLY when the update actually went
      // out (engine returns false on closed socket / unsupported model);
      // a dropped update stays retryable on the next turn, and success is
      // never reported for a message that was not sent.
      if (updateEmotionInstruction(next)) lastInstructionRef.current = next;
    });
    return () => { offCmd(); offHint(); };
  }, [start, stop, setMuted, interrupt, updateEmotionInstruction]);

  return <audio ref={audioRef} hidden />;
}

export default VoiceEngine;
