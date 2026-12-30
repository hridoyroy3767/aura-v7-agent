import { useCallback, useEffect, useRef, useState } from "react";

export type LiveEvent = {
  type: string;
  reason?: string;
  error?: { message?: string };
  serverContent?: {
    inputTranscription?: { text?: string };
    outputTranscription?: { text?: string };
    modelTurn?: { parts?: Array<{ inlineData?: { data?: string; mimeType?: string } }> };
    interrupted?: boolean;
    /** v13.12 — the Live turn boundary: finalize both transcription sides. */
    turnComplete?: boolean;
    /** v13.25.3 — server VAD activity signals (present on some Live configs;
        treated as corroborating boundaries only, never required). */
    activityStart?: boolean;
    activityEnd?: boolean;
  };
  toolCall?: { functionCalls?: Array<{ id?: string; name?: string; args?: Record<string, unknown> }> };
  toolCallCancellation?: { ids?: string[] };
  /** v13.25.13 — server lifecycle notices for session resumption. */
  goAway?: { timeLeft?: string };
  sessionResumptionUpdate?: { newHandle?: string; resumable?: boolean };
  [key: string]: unknown;
};

type LiveState = {
  status: "idle" | "connecting" | "connected" | "reconnecting" | "stopping" | "closed";
  error: string | null;
  muted: boolean;
  playbackBlocked: boolean;
};

const initialState: LiveState = { status: "idle", error: null, muted: false, playbackBlocked: false };

export function useLiveVoice(options: { url?: string; invokeTool?: (verb: string, args: Record<string, unknown>) => Promise<unknown>; onEvent?: (event: LiveEvent) => void | Promise<void>; remint?: (handle: string | null) => Promise<{ url: string; setup: Record<string, unknown> }> } = {}) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const controller = useRef<ReturnType<typeof createLiveVoice> | null>(null);
  const mounted = useRef(false);
  const latest = useRef(options);
  const [call, setCall] = useState(initialState);

  useEffect(() => { latest.current = options; });
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      const voice = controller.current;
      controller.current = null;
      voice?.stop();
    };
  }, []);

  const start = useCallback((session?: { url?: string; direct?: boolean; setup?: Record<string, unknown>; muted?: boolean;
    /** v13.25.1 — Settings → Voice, wired for real: exact mic constraint. */
    inputDeviceId?: string | null;
    /** v13.25.1 — Settings → Voice output pick (AudioContext.setSinkId when available). */
    outputDeviceId?: string | null;
    /** v13.25.1 — barge-in toggle: false = never cut playback on server interrupt. */
    allowInterruption?: boolean;
    /** v13.25.2 — true only for models with documented mid-session
        contextUpdate support (Gemini 3.8 Live / 4 Live / Live 1). */
    supportsContextUpdate?: boolean;
    /** v13.26.42 AUTH-01/02 — owner-speaker gate (buffer-then-verify):
        when armed, mic audio is buffered per utterance and only forwarded
        to Gemini after verifyUtterance judges it the enrolled owner. */
    speakerGate?: boolean;
    verifyUtterance?: (audioB64: string) => Promise<{ verdict: string; score: number | null }> }) => {
    if (!mounted.current || controller.current) return;
    let endpoint: URL;
    try {
      endpoint = new URL(session?.url ?? latest.current.url ?? "/api/live", window.location.href);
      if (endpoint.protocol === "https:") endpoint.protocol = "wss:";
      else if (endpoint.protocol === "http:") endpoint.protocol = "ws:";
      if (endpoint.protocol !== "ws:" && endpoint.protocol !== "wss:") throw new Error("Unsupported voice protocol");
    } catch {
      setCall({ ...initialState, error: "Invalid voice connection URL." });
      return;
    }
    const initiallyMuted = session?.muted === true
    const voice = createLiveVoice({ url: endpoint.href, direct: session?.direct === true, setup: session?.setup, muted: initiallyMuted,
      inputDeviceId: session?.inputDeviceId ?? null, outputDeviceId: session?.outputDeviceId ?? null,
      allowInterruption: session?.allowInterruption !== false,
      supportsContextUpdate: session?.supportsContextUpdate === true,
      speakerGate: session?.speakerGate === true,
      verifyUtterance: session?.verifyUtterance,
      invokeTool: latest.current.invokeTool, onEvent(event) {
      if (!mounted.current || controller.current !== voice) return;
      if (event.type === "app.connected") setCall((p) => ({ ...p, status: "connected" }));
      else if (event.type === "app.reconnecting") setCall((p) => ({ ...p, status: "reconnecting" }));
      else if (event.type === "app.reconnected") setCall((p) => ({ ...p, status: "connected" }));
      else if (event.type === "app.stopping") setCall((p) => ({ ...p, status: "stopping" }));
      else if (event.type === "app.closed") {
        controller.current = null;
        setCall((p) => ({ ...p, status: "closed", muted: false, playbackBlocked: false }));
      } else if (event.type === "app.playback.blocked" || event.type === "app.playback.resumed") {
        setCall((p) => ({ ...p, playbackBlocked: event.type === "app.playback.blocked" }));
      } else if (event.type === "app.error") setCall((p) => ({ ...p, error: event.error?.message ?? "Voice request failed." }));
      try { void Promise.resolve(latest.current.onEvent?.(event)).catch(() => {}); } catch { /* UI callback is isolated */ }
    } });
    controller.current = voice;
    setCall({ ...initialState, status: "connecting", muted: initiallyMuted });
    void voice.start();
  }, []);

  const stop = useCallback(() => controller.current?.stop(), []);
  const setMuted = useCallback((muted: boolean) => {
    if (controller.current?.setMuted(muted)) setCall((p) => ({ ...p, muted }));
  }, []);
  const resumePlayback = useCallback(() => { void controller.current?.resumePlayback(); }, []);
  /** v13.25.1 — stop current playback NOW (the UI interrupt / barge-in button);
      the session stays connected and listening. */
  const interrupt = useCallback(() => { controller.current?.interrupt(); }, []);
  /** v13.25.2 — send a per-turn emotion instruction update (true = sent). */
  const updateEmotionInstruction = useCallback(
    (instruction: string) => controller.current?.updateEmotionInstruction(instruction) ?? false, []);
  return { ...call, audioRef, start, stop, setMuted, resumePlayback, interrupt, updateEmotionInstruction };
}

type VoiceOptions = { url: string; direct?: boolean; setup?: Record<string, unknown>; muted?: boolean; onEvent: (event: LiveEvent) => void;
  inputDeviceId?: string | null; outputDeviceId?: string | null; allowInterruption?: boolean;
  /** v13.25.2 — caller-computed (model-gated) contextUpdate support. */
  supportsContextUpdate?: boolean;
  /** v13.25.13 — mint a FRESH one-use token + setup for a reconnect; the
      resumption handle (when we hold one) rides inside the locked setup so
      Google restores the conversation instead of starting over. */
  remint?: (handle: string | null) => Promise<{ url: string; setup: Record<string, unknown> }>;
  /** v13.26.42 AUTH-01/02 — speaker gate: buffer each utterance, verify
      (on-device), forward ONLY owner audio to Gemini. Fail-closed. */
  speakerGate?: boolean;
  verifyUtterance?: (audioB64: string) => Promise<{ verdict: string; score: number | null }>;
  /** v7.5: packaged voice-to-PC bridge. A model `toolCall` runs through here — the
   *  caller wires it to the runtime's `ToolInvoke` IPC op (untrusted path; every
   *  ALLOW verb executes on the spoken instruction since v13.16 — there is no
   *  approval step — and the runtime returns the real result). Missing → every
   *  call answers with an honest error, never a fake
   *  success and never a silent hang. */
  invokeTool?: (verb: string, args: Record<string, unknown>) => Promise<unknown> };
const TARGET_RATE = 16_000;

/**
 * v13.25.2 — REAL microphone measurement. Before this round the UI "levels"
 * were fixed event flags (0.15 connected / 0.4 heard / 0.5 speaking) and no
 * code ever measured the PCM that is streamed to Gemini. These helpers run
 * on the actual Float32 samples in the mic callback (and on the decoded
 * assistant PCM before playback) — nothing here retains audio.
 */
export interface FrameMeasurement { rms: number; peak: number; meanAbs: number }

/** v13.25.13 — the resumption handle carried by a server event, if any.
    *  Only a resumable update with a non-empty handle counts: a stale or
    *  empty handle would resume the WRONG snapshot or none at all. */
export function resumptionHandleFromEvent(event: LiveEvent): string | null {
  const u = event.sessionResumptionUpdate;
  if (u?.resumable === true && typeof u.newHandle === "string" && u.newHandle) return u.newHandle;
  return null;
}

/** v13.26.40 VOICE-01 — UNLIMITED supervised reconnect. The old design
 *  gave up after 5 attempts (~31s window) and fail()ed: field symptom
 *  "voice dies after a while, reconnects fail". The supervisor now lives
 *  until the user presses STOP AI. Backoff grows 1s→2s→…→16s then
 *  PLATEAUS at 30s (a long network outage retries forever at a sane
 *  cadence; the attempt counter resets only on a successful setup).
 *  Permanent errors (auth rejected, permission/policy close codes) are
 *  classified separately and stop retrying with an honest message —
 *  retrying a refused API key as if it were a network hiccup is exactly
 *  the old bug's twin. */
export const RECONNECT_DELAYS_MS = [1000, 2000, 4000, 8000, 16000, 30000] as const;
export function nextReconnectDelayMs(attempt: number): number {
  const i = Math.max(0, Math.min(Math.trunc(attempt), RECONNECT_DELAYS_MS.length - 1));
  return RECONNECT_DELAYS_MS[i] ?? 30000;
}

/** Close codes that mean "permanent refusal", never "network hiccup":
 *  1008 policy violation (bad key / refused setup), 4401 unauthorized,
 *  4403 forbidden. Retrying these burns the plateau forever and lies to
 *  the user; the supervisor fails once with the real reason instead. */
export const PERMANENT_CLOSE_CODES: ReadonlySet<number> = new Set([1008, 4401, 4403]);
export function isPermanentVoiceError(error: unknown): boolean {
  const text = `${(error as { name?: string })?.name ?? ""} ${error instanceof Error ? error.message : String(error ?? "")}`;
  return /\b401\b|\b403\b|api[_ ]?key|unauthorized|forbidden|permission denied/i.test(text);
}
export const AUTH_ERROR_MESSAGE =
  "Authentication error — the Gemini Live API key was rejected. Fix the key in Settings → Providers, then press START AI again.";

export function measureFrame(samples: Float32Array): FrameMeasurement {
  if (!samples.length) return { rms: 0, peak: 0, meanAbs: 0 };
  let sumSq = 0;
  let sumAbs = 0;
  let peak = 0;
  for (let i = 0; i < samples.length; i += 1) {
    const v = samples[i] ?? 0;
    sumSq += v * v;
    const a = Math.abs(v);
    sumAbs += a;
    if (a > peak) peak = a;
  }
  return { rms: Math.sqrt(sumSq / samples.length), peak, meanAbs: sumAbs / samples.length };
}

/**
 * Display normalization ONLY (0..1 for meters/orb): speech RMS typically
 * lands 0.02..0.25 on a laptop mic, so rms*4 maps conversational speech
 * into the visible range. This is NOT an emotion score — the emotion
 * pipeline receives the same normalized levels the Python side was already
 * calibrated for (mean level / variation), now derived from real samples.
 */
export function normalizeLevel(rms: number): number {
  if (!Number.isFinite(rms) || rms <= 0) return 0;
  return Math.min(1, rms * 4);
}

/** Per-UTTERANCE aggregates over normalized mic levels. v13.25.3: these
 *  accumulate ONLY while a locally-endpointed user utterance is active —
 *  session silence and assistant playback never enter them (the v13.25.2
 *  turnComplete-reset design mixed response-time silence into the mean). */
export interface TurnAudioStats {
  frames: number;
  activeFrames: number;
  energy: number;        // mean normalized level over the turn's frames
  variation: number;     // std-dev of normalized levels (expressiveness proxy)
  peak: number;          // peak sample amplitude seen this turn (raw 0..1)
  windowSeconds: number; // first→last processed frame span
}

/** A finished user utterance, retained until the shim correlates it with
 *  the final transcript (by id) or the small FIFO queue rolls it out. */
export interface CompletedUtterance extends TurnAudioStats {
  id: number;
  startedAt: number;
  endedAt: number;
  interrupted: boolean;
}

const VOICE_ACTIVE_LEVEL = 0.04;   // normalized level ≈ RMS 0.01 — speech floor
/** Local endpointing (v13.25.3): an utterance OPENS after this many
 *  consecutive above-floor frames and ENDS after this much continuous
 *  below-floor time — the hangover keeps natural sentence pauses inside
 *  one utterance while separating consecutive utterances. */
export const UTTERANCE_START_FRAMES = 2;
export const UTTERANCE_HANGOVER_MS = 1500;
/** While the assistant plays, the start bar rises: speaker echo bleeding
 *  into the mic is not the user barging in (real barge-in speech clears it). */
export const PLAYBACK_START_MULT = 1.6;
/** v13.26.27 FIELD FIX — double voice ("দুজন কথা বলছে"): while assistant
 *  audio plays, mic frames UNDER this level are speaker leakage (the
 *  laptop mic hearing the agent's own voice — AEC alone does not always
 *  stop it), not the user. They are measured but NEVER sent to Gemini:
 *  sending them makes the model hear itself and talk over itself. A real
 *  barge-in at conversational loudness clears this bar (level 0.1 ≈ RMS
 *  0.025, ~2.5x the speech floor). With barge-in OFF the gate is hard. */
export const BARGE_IN_LEVEL = 0.1;
/** A server `interrupted` finalizes an utterance only once it has actually
 *  accumulated this many frames — an interrupt landing the instant speech
 *  starts must not split one natural utterance into a stub + remainder. */
const INTERRUPT_FINALIZE_MIN_FRAMES = 4;
/** Completed utterances retained for transcript correlation (FIFO). */
const COMPLETED_QUEUE_MAX = 3;
const MEASURE_EMIT_MS = 100;       // throttle for measurement events (10 Hz max)
const round4 = (v: number) => Math.round(v * 10000) / 10000;

function downsample(samples: Float32Array, fromRate: number): Int16Array {
  if (fromRate === TARGET_RATE) {
    const result = new Int16Array(samples.length);
    for (let i = 0; i < samples.length; i++) result[i] = Math.max(-1, Math.min(1, samples[i] ?? 0)) * 32767;
    return result;
  }
  const ratio = fromRate / TARGET_RATE;
  const length = Math.floor(samples.length / ratio);
  const result = new Int16Array(length);
  for (let i = 0; i < length; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(Math.floor((i + 1) * ratio), samples.length);
    let sum = 0;
    for (let j = start; j < end; j++) sum += samples[j] ?? 0;
    const sample = sum / Math.max(1, end - start);
    result[i] = Math.max(-1, Math.min(1, sample)) * 32767;
  }
  return result;
}

function pcmBase64(samples: Int16Array): string {
  const bytes = new Uint8Array(samples.buffer, samples.byteOffset, samples.byteLength);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

function describeFrame(data: unknown): string {
  // Shape and size only — never the payload (it may be audio or transcript).
  if (data === null) return "null";
  if (Array.isArray(data)) return "array";
  const type = typeof data;
  if (type !== "object") return type;
  const tag = Object.prototype.toString.call(data).slice(8, -1);
  const sized = data as { byteLength?: unknown; size?: unknown };
  if (typeof sized.byteLength === "number") return `${tag}(${sized.byteLength})`;
  if (typeof sized.size === "number") return `${tag}(${sized.size})`;
  return tag;
}

export async function decodeLiveEvent(data: unknown): Promise<LiveEvent> {
  let text: string;
  if (typeof data === "string") {
    text = data;
  } else if (typeof data === "object" && data !== null && Object.prototype.toString.call(data) === "[object ArrayBuffer]") {
    text = new TextDecoder().decode(new Uint8Array(data as ArrayBuffer));
  } else if (ArrayBuffer.isView(data)) {
    text = new TextDecoder().decode(data as ArrayBufferView);
  } else if (typeof data === "object" && data !== null &&
      (Object.prototype.toString.call(data) === "[object Blob]" || typeof (data as { text?: unknown }).text === "function")) {
    const blob = data as Blob;
    if (typeof blob.text === "function") {
      text = await blob.text();
    } else {
      text = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result ?? ""));
        reader.onerror = () => reject(new Error("Live response could not be read"));
        reader.readAsText(blob);
      });
    }
  } else {
    throw new TypeError(`unsupported Gemini Live message type: ${describeFrame(data)}`);
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    // Fixed wording on purpose: JSON.parse messages echo payload snippets.
    throw new TypeError("Gemini Live response was not valid JSON");
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new TypeError("Gemini Live response was not a JSON object");
  }
  return parsed as LiveEvent;
}

function createLiveVoice(options: VoiceOptions) {
  let state: "starting" | "active" | "reconnecting" | "stopping" | "closed" = "starting";
  let socket: WebSocket | undefined;
  let stream: MediaStream | undefined;
  let context: AudioContext | undefined;
  let processor: ScriptProcessorNode | undefined;
  let source: MediaStreamAudioSourceNode | undefined;
  let muteNode: GainNode | undefined;
  let timeout: ReturnType<typeof setTimeout> | undefined;
  // v13.25.13 — session-resumption supervisor state. Google ends every
  // connection after ~10 minutes (goAway ~60s ahead); without resumption
  // that was a hard voice death. These survive across reconnects; the mic
  // stream and AudioContext deliberately do too (release() is terminal).
  let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
  let goAwayTimer: ReturnType<typeof setTimeout> | undefined;
  let resumptionHandle: string | null = null;
  let userStopped = false;
  let everActivated = false;
  let micConnected = false;
  let reconnectAttempts = 0;
  // v13.26.42 AUTH-01/02 — speaker-gate buffer. Only used when
  // options.speakerGate is armed (owner enrolled): mic PCM is buffered
  // per utterance, verified on-device, and forwarded to Gemini ONLY on
  // an "owner" verdict (fail-closed otherwise — see flushGate).
  let gateChunks: Int16Array[] = [];
  let gateSamples = 0;
  const GATE_FLUSH_SAMPLES = 320000; // 20s cap per buffered segment
  // v13.26.44 — serialization + bounded verify payload. flushGate used to
  // fire each verify independently: two back-to-back utterances could
  // finish out of order and the SECOND one's audio reached Gemini first
  // (words reordered). Verifies now run through gateChain in flush order,
  // and a discard/mute/stop bumps gateGeneration so audio captured before
  // the discard can never be forwarded after it. The verify call itself
  // only needs the first 10s (embeddings saturate long before); the FULL
  // utterance is still forwarded on an owner verdict.
  const GATE_VERIFY_MAX_SAMPLES = 160000; // 10s prefix sent for the verdict
  let gateChain: Promise<void> = Promise.resolve();
  let gateGeneration = 0;
  function gatePush(pcm: Int16Array) {
    gateChunks.push(pcm);
    gateSamples += pcm.length;
    if (gateSamples >= GATE_FLUSH_SAMPLES) flushGate();
  }
  function flushGate() {
    if (!gateChunks.length) return;
    const chunks = gateChunks;
    gateChunks = [];
    gateSamples = 0;
    const verify = options.verifyUtterance;
    if (!verify) {
      for (const c of chunks) send({ realtimeInput: { audio: { data: pcmBase64(c), mimeType: "audio/pcm;rate=16000" } } });
      return;
    }
    const all = new Int16Array(chunks.reduce((n, c) => n + c.length, 0));
    let off = 0;
    for (const c of chunks) { all.set(c, off); off += c.length; }
    if (all.length < 8000) return; // <0.5s: nothing to judge, nothing to say
    const gen = gateGeneration;
    const verifyPart = all.length > GATE_VERIFY_MAX_SAMPLES ? all.subarray(0, GATE_VERIFY_MAX_SAMPLES) : all;
    gateChain = gateChain.then(async () => {
      if (gen !== gateGeneration) return;
      try {
        const res = await verify(pcmBase64(verifyPart));
        if (gen !== gateGeneration) return;
        if (res.verdict === "owner" || res.verdict === "not_enrolled") {
          for (let i = 0; i < all.length; i += 32000) {
            send({ realtimeInput: { audio: { data: pcmBase64(all.subarray(i, i + 32000)), mimeType: "audio/pcm;rate=16000" } } });
          }
        } else {
          emit({ type: "app.speaker", verdict: res.verdict, score: res.score });
        }
      } catch {
        if (gen === gateGeneration) emit({ type: "app.speaker", verdict: "unavailable", score: null });
      }
    }).catch(() => { /* one bad verdict must never jam the chain */ });
  }
  // v13.25.7 — voice-start phase timings (performance.now marks; reported on
  // app.connected so the status surface can show where start time went).
  let startT0 = 0;
  let micReadyAt = 0;
  let socketOpenAt = 0;
  let micPromise: Promise<MediaStream> | undefined;
  let muted = options.muted === true;
  let nextPlayTime = 0;
  const playing = new Set<AudioBufferSourceNode>();
  // v13.25.2 — measurement state (session-scoped; the closure is recreated
  // per start(), so a new session always begins from zero).
  let micFrames = 0;
  let echoGatedFrames = 0;   // v13.26.27 — playback-gated mic frames (diagnostics)
  let lastMicFrameTs = 0;
  let lastActiveTs = 0;
  let inputLevelSm = 0;
  let outputLevelSm = 0;
  let lastOutputChunkTs = 0;
  let lastRms = 0;
  let lastPeak = 0;
  let lastMeasuredEmit = 0;
  let permissionState: "unknown" | "granted" | "denied" | "unavailable" = "unknown";
  let inputFellBack = false;
  let outputFellBack = false;
  let outputUnsupported = false;
  let deviceChangeHandler: (() => void) | null = null;
  let activeEmotionInstruction: string | null = null;
  const turnAgg = { count: 0, sum: 0, sumSq: 0, active: 0, peak: 0, firstTs: 0, lastTs: 0 };
  function resetTurnAgg() {
    turnAgg.count = 0; turnAgg.sum = 0; turnAgg.sumSq = 0;
    turnAgg.active = 0; turnAgg.peak = 0; turnAgg.firstTs = 0; turnAgg.lastTs = 0;
  }
  // ── v13.25.3 utterance lifecycle (local endpointing on measured PCM) ────
  // Session stats (micFrames etc.) live separately and never feed emotion;
  // turnAgg below is the CURRENT utterance only.
  let utteranceSeq = 0;
  let utteranceId = 0;
  let utteranceActive = false;
  let utteranceStartStreak = 0;
  let utteranceLastAboveTs = 0;
  const pendingStartFrames: Array<{ level: number; peak: number; ts: number }> = [];
  const completedUtterances: CompletedUtterance[] = [];
  function foldUtteranceFrame(level: number, peak: number, now: number) {
    turnAgg.count += 1;
    turnAgg.sum += level;
    turnAgg.sumSq += level * level;
    if (level >= VOICE_ACTIVE_LEVEL) turnAgg.active += 1;
    if (!turnAgg.firstTs) turnAgg.firstTs = now;
    turnAgg.lastTs = now;
    if (peak > turnAgg.peak) turnAgg.peak = peak;
  }
  function startUtterance(now: number) {
    utteranceSeq += 1;
    utteranceId = utteranceSeq;
    utteranceActive = true;
    resetTurnAgg();
    for (const f of pendingStartFrames) foldUtteranceFrame(f.level, f.peak, f.ts);
    pendingStartFrames.length = 0;
    utteranceStartStreak = 0;
    utteranceLastAboveTs = now;
  }
  function endUtterance(interrupted: boolean) {
    if (!utteranceActive) return;
    utteranceActive = false;
    utteranceStartStreak = 0;
    pendingStartFrames.length = 0;
    const endedAt = Date.now();
    completedUtterances.push({
      ...turnSnapshot(), id: utteranceId,
      startedAt: turnAgg.firstTs || endedAt, endedAt, interrupted,
    });
    if (completedUtterances.length > COMPLETED_QUEUE_MAX) {
      completedUtterances.splice(0, completedUtterances.length - COMPLETED_QUEUE_MAX);
    }
    resetTurnAgg();
    // v13.26.42: utterance boundary = speaker-gate decision point.
    if (options.speakerGate) flushGate();
    emitMeasured(true);   // forced: the shim correlates on this completion
  }
  /** Mute / session end mid-utterance: the audio was never sent anywhere, so
      its measurements are DISCARDED — never offered for transcript matching. */
  function discardUtterance() {
    utteranceActive = false;
    utteranceStartStreak = 0;
    pendingStartFrames.length = 0;
    gateChunks = []; gateSamples = 0; gateGeneration += 1;   // v13.26.42: muted/discarded audio never reaches the gate; v13.26.44: already-queued verdicts for it are dropped too
    resetTurnAgg();
  }
  function utteranceState(): "idle" | "active" | "hangover" {
    if (!utteranceActive) return "idle";
    return Date.now() - utteranceLastAboveTs > 250 ? "hangover" : "active";
  }
  function turnSnapshot(): TurnAudioStats {
    const n = turnAgg.count;
    if (!n) return { frames: 0, activeFrames: 0, energy: 0, variation: 0, peak: 0, windowSeconds: 0 };
    const mean = turnAgg.sum / n;
    const variance = Math.max(0, turnAgg.sumSq / n - mean * mean);
    return {
      frames: n,
      activeFrames: turnAgg.active,
      energy: round4(mean),
      variation: round4(Math.sqrt(variance)),
      peak: round4(turnAgg.peak),
      windowSeconds: round4(Math.max(0, turnAgg.lastTs - turnAgg.firstTs) / 1000),
    };
  }
  /** Throttled REAL measurement event (input and output measured separately).
      Emitted from the mic callback, on playback chunks, and forced on
      mute/interrupt/stop transitions so meters never freeze on stale values. */
  function emitMeasured(force = false) {
    const now = Date.now();
    if (!force && now - lastMeasuredEmit < MEASURE_EMIT_MS) return;
    lastMeasuredEmit = now;
    if (lastOutputChunkTs && now - lastOutputChunkTs > 180) outputLevelSm *= 0.7;
    const utt = turnSnapshot();
    emit({
      type: "app.audio.measured",
      inputLevel: round4(inputLevelSm),
      outputLevel: round4(outputLevelSm),
      micFrames,
      lastMicFrameTs,
      voiceActive: !muted && lastActiveTs > 0 && now - lastActiveTs < 1200,
      rms: round4(lastRms),
      peak: round4(lastPeak),
      // v13.25.3 — `turn`/`utterance` = the CURRENT utterance's live
      // aggregates (0 frames while idle); completedUtterances = finished
      // utterances awaiting transcript correlation in the shim (by id).
      turn: utt,
      utterance: { id: utteranceId, state: utteranceState(), startedAt: turnAgg.firstTs || 0, ...utt },
      completedUtterances: [...completedUtterances],
      diagnostics: {
        permission: permissionState,
        audioContextState: context?.state ?? "none",
        socketState: socket ? socket.readyState : -1,
        inputDeviceId: (options.inputDeviceId ?? "").trim() || null,
        outputDeviceId: (options.outputDeviceId ?? "").trim() || null,
        inputFellBack,
        outputFellBack,
        outputUnsupported,
        playing: playing.size > 0,
        echoGatedFrames,
        endpointing: "local-hangover",
        hangoverMs: UTTERANCE_HANGOVER_MS,
      },
    } as LiveEvent);
  }

  function emit(event: LiveEvent) { options.onEvent(event); }
  function send(payload: object) {
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(payload));
  }
  // ── v7.5: packaged voice → PC tools (the P0 bridge) ──────────────────────
  const cancelledCalls = new Set<string>();
  function newCallId(): string {
    const c = globalThis.crypto as { randomUUID?: () => string } | undefined;
    return typeof c?.randomUUID === "function" ? c.randomUUID() : `call-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }
  async function runClientToolCalls(calls: NonNullable<LiveEvent["toolCall"]>["functionCalls"]): Promise<void> {
    const functionResponses: Array<Record<string, unknown>> = [];
    for (const call of calls ?? []) {
      const id = typeof call.id === "string" && call.id ? call.id : newCallId();
      const name = typeof call.name === "string" ? call.name : "";
      const args = call.args && typeof call.args === "object" ? call.args : {};
      if (cancelledCalls.delete(id)) continue;      // cancelled while queued
      let outcome: Record<string, unknown>;
      try {
        if (!name) throw new Error("tool call had no name");
        if (!options.invokeTool) throw new Error("tool bridge unavailable");
        const raw = await options.invokeTool(name, args);
        outcome = (raw && typeof raw === "object" ? raw : { ok: true, result: raw }) as Record<string, unknown>;
      } catch (error) {
        // A refusal (E_POLICY_DENY), a missing bridge, or a runtime failure — all
        // become honest, speakable errors. Never a silent no-op.
        const code = error instanceof Error ? error.message : String(error ?? "");
        const match = /\bE_[A-Z_]+/.exec(code);
        outcome = { ok: false, verb: name, error: { code: match ? match[0] : "E_TOOL_FAILED", message: code.slice(0, 300) } };
      }
      functionResponses.push({ id, name, response: { output: JSON.stringify(outcome) } });
      emit({
        type: "app.tool",
        verb: name,
        ok: Boolean(outcome.ok),
        detail: outcome.ok ? "done" : (() => {
          const e = outcome.error as { code?: string; message?: string } | undefined
          const reason = (e?.message ?? "").trim()
          return reason ? `${e?.code ?? "E_TOOL_FAILED"} — ${reason.slice(0, 160)}` : String(e?.code ?? "E_TOOL_FAILED")
        })(),
      });
    }
    if (functionResponses.length > 0) send({ toolResponse: { functionResponses } });
  }
  function stopPlayback() {
    for (const node of playing) { try { node.stop(); } catch { /* already ended */ } }
    playing.clear();
    nextPlayTime = context?.currentTime ?? 0;
    // v13.25.2 — playback really stopped: the meter must say so immediately.
    outputLevelSm = 0;
    lastOutputChunkTs = 0;
    emitMeasured(true);
  }
  function release() {
    if (state === "closed") return;
    state = "closed";
    clearTimeout(timeout);
    clearTimeout(reconnectTimer); clearTimeout(goAwayTimer);
    userStopped = true;
    if (deviceChangeHandler) {
      try { navigator.mediaDevices?.removeEventListener?.("devicechange", deviceChangeHandler); } catch { /* noop */ }
      deviceChangeHandler = null;
    }
    inputLevelSm = 0; lastRms = 0; lastPeak = 0; lastActiveTs = 0;
    discardUtterance(); completedUtterances.length = 0;
    processor?.disconnect(); source?.disconnect(); muteNode?.disconnect();
    stream?.getTracks().forEach((track) => track.stop());
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close(1000, "Call ended");
    stopPlayback();
    if (context && context.state !== "closed") void context.close();
    emit({ type: "app.closed" });
  }
  function fail(message: string, reason: string) {
    if (state === "closed" || state === "stopping") return;
    emit({ type: "app.error", reason, error: { message } });
    release();
  }
  function playPcm(encoded: string) {
    if (!context) return;
    const binary = atob(encoded);
    const count = Math.floor(binary.length / 2);
    const buffer = context.createBuffer(1, count, 24_000);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < count; i++) {
      const sample = (binary.charCodeAt(i * 2) | (binary.charCodeAt(i * 2 + 1) << 8));
      channel[i] = (sample >= 32768 ? sample - 65536 : sample) / 32768;
    }
    // v13.25.2 — measure the actual assistant PCM being played (real output
    // level; silence clips correctly read ~0).
    const played = measureFrame(channel);
    outputLevelSm = Math.max(normalizeLevel(played.rms), outputLevelSm * 0.85);
    lastOutputChunkTs = Date.now();
    emitMeasured();
    const node = context.createBufferSource();
    node.buffer = buffer;
    node.connect(context.destination);
    const startAt = Math.max(context.currentTime + 0.025, nextPlayTime);
    nextPlayTime = startAt + buffer.duration;
    playing.add(node);
    node.onended = () => { playing.delete(node); node.disconnect(); };
    node.start(startAt);
  }
  function connectMicrophone() {
    if (!context || !stream || state !== "active") return;
    source = context.createMediaStreamSource(stream);
    processor = context.createScriptProcessor(4096, 1, 1);
    muteNode = context.createGain();
    muteNode.gain.value = 0;
    processor.onaudioprocess = ({ inputBuffer }) => {
      if (state === "closed" || state === "stopping") return;
      if (state !== "active" || socket?.readyState !== WebSocket.OPEN) {
        // v13.25.13 — reconnect gap (or pre-setup): audio captured now
        // reaches nobody. Discard it honestly (never folded into an
        // utterance, never sent late) while the meter decays.
        inputLevelSm *= 0.7; lastRms = 0; lastPeak = 0;
        discardUtterance();
        emitMeasured();
        return;
      }
      const samples = inputBuffer.getChannelData(0);
      if (muted) {
        // Muted: send nothing, count nothing, open no utterance, and let the
        // meter fall to zero (room noise behind a mute is never speech).
        inputLevelSm *= 0.7; lastRms = 0; lastPeak = 0;
        utteranceStartStreak = 0; pendingStartFrames.length = 0;
        emitMeasured();
        return;
      }
      // v13.25.2 — measure the REAL incoming samples first, then stream the
      // exact same buffer to Gemini (measurement never alters the PCM path).
      const m = measureFrame(samples);
      const now = Date.now();
      micFrames += 1;
      lastMicFrameTs = now;
      lastRms = m.rms; lastPeak = m.peak;
      const level = normalizeLevel(m.rms);
      inputLevelSm = Math.max(level, inputLevelSm * 0.72);   // fast attack, gentle release
      // v13.26.27 — echo gate (see BARGE_IN_LEVEL): while assistant audio
      // is sounding, quiet frames are its own speaker leakage. Measured
      // honestly (meter above) but never folded into an utterance and
      // never sent — Gemini must not hear itself talk.
      if (playing.size > 0 && (options.allowInterruption === false || level < BARGE_IN_LEVEL)) {
        echoGatedFrames += 1;
        emitMeasured();
        return;
      }
      if (level >= VOICE_ACTIVE_LEVEL) lastActiveTs = now;
      // v13.25.3 — utterance endpointing on REAL levels: pre-speech silence
      // never enters an aggregate; a pause under the hangover stays inside
      // the utterance; playback raises the start bar (echo ≠ barge-in).
      if (utteranceActive) {
        foldUtteranceFrame(level, m.peak, now);
        if (level >= VOICE_ACTIVE_LEVEL) utteranceLastAboveTs = now;
        else if (now - utteranceLastAboveTs > UTTERANCE_HANGOVER_MS) endUtterance(false);
      } else {
        const startBar = VOICE_ACTIVE_LEVEL * (playing.size > 0 ? PLAYBACK_START_MULT : 1);
        if (level >= startBar) {
          pendingStartFrames.push({ level, peak: m.peak, ts: now });
          utteranceStartStreak += 1;
          if (utteranceStartStreak >= UTTERANCE_START_FRAMES) startUtterance(now);
        } else {
          pendingStartFrames.length = 0;
          utteranceStartStreak = 0;
        }
      }
      emitMeasured();
      const pcm = downsample(samples, context!.sampleRate);
      if (pcm.length) {
        // v13.26.42: with the speaker gate armed the frame is BUFFERED
        // (verified at utterance end) instead of streamed live.
        if (options.speakerGate) gatePush(pcm);
        else send({ realtimeInput: { audio: { data: pcmBase64(pcm), mimeType: "audio/pcm;rate=16000" } } });
      }
    };
    source.connect(processor);
    processor.connect(muteNode);
    muteNode.connect(context.destination);
  }
  async function activate() {
    if (state !== "starting" && state !== "reconnecting") return;
    const resumed = everActivated;
    // v13.25.7 — the mic was acquired in PARALLEL with the socket handshake;
    // by setupComplete it is normally already ready. A rejection here was
    // already routed through failStartup() by the mic promise's own catch.
    if (micPromise) {
      try { stream = await micPromise; } catch { return; }
    }
    if (state !== "starting" && state !== "reconnecting") return;
    state = "active";
    clearTimeout(timeout);
    reconnectAttempts = 0;
    if (!micConnected) {
      connectMicrophone();
      micConnected = true;
    }
    everActivated = true;
    if (resumed) {
      // v13.25.13 — session resumed with its context intact: NO new
      // greeting (the model keeps the conversation), and a distinct event
      // so the UI does NOT reset transcripts mid-conversation.
      emit({ type: "app.reconnected" });
      return;
    }
    send({ realtimeInput: { text: "Start the conversation naturally. Greet the user briefly and ask how you can help. Speak in the language the user uses." } });
    const now = performance.now();
    emit({ type: "app.connected", timings: {
      totalMs: Math.round(now - startT0),
      micMs: micReadyAt ? Math.round(micReadyAt - startT0) : null,
      connectMs: socketOpenAt ? Math.round(socketOpenAt - startT0) : null,
      setupMs: Math.round(now - (socketOpenAt || startT0)),
    } });
  }

  // v13.25.2 — a denied permission and a missing microphone are different
  // problems with different fixes; say which one actually happened.
  // v13.25.7 — shared by start()'s catch and the overlapped mic promise.
  function failStartup(error: unknown) {
    const errName = (error as { name?: string } | null)?.name ?? "";
    if (errName === "NotAllowedError" || errName === "SecurityError") {
      permissionState = "denied";
      fail("Microphone permission denied — allow microphone access for AURA in Windows Settings (Privacy & security → Microphone), then press START AI again.", "startup");
    } else if (errName === "NotFoundError" || errName === "OverconstrainedError") {
      permissionState = "unavailable";
      fail("No microphone found — connect a microphone, then press START AI again.", "startup");
    } else {
      fail(error instanceof Error ? error.message : "Microphone startup failed", "startup");
    }
  }

  function teardownSocket() {
    const s = socket;
    socket = undefined;
    if (!s) return;
    s.onopen = null; s.onmessage = null; s.onerror = null; s.onclose = null;
    try { if (s.readyState < WebSocket.CLOSING) s.close(1000, "reconnecting"); } catch { /* already gone */ }
  }

  // v13.25.13 — the session supervisor. Gemini Live ends every connection
  // after ~10 minutes (goAway ~60s ahead) and can also drop idle sockets
  // without notice; neither may kill the conversation any more. Reconnect
  // with the latest resumption handle (context intact); each attempt
  // mints a FRESH one-use token+setup via options.remint, so an expired
  // session token self-heals instead of poisoning every retry.
  // v13.26.40 VOICE-01 — the supervisor NEVER gives up on network-class
  // failures: it retries until the user presses STOP AI (stop() clears
  // the timer, sets userStopped, and every entry point re-checks). The
  // attempt counter resets only in activate() (a real setup succeeded),
  // so backoff honestly grows across an outage and resets after recovery.
  // Only PERMANENT refusals (auth/policy — see PERMANENT_CLOSE_CODES /
  // isPermanentVoiceError) terminate, with the actual reason named.
  // The microphone stream + AudioContext deliberately SURVIVE reconnects —
  // release() (user stop / permanent failure) is the only teardown.
  function scheduleReconnect(reason: string): void {
    if (userStopped || state === "stopping" || state === "closed") return;
    if (reconnectTimer) return;
    if (!everActivated) { fail("The Gemini Live connection closed", "socket"); return; }
    state = "reconnecting";
    discardUtterance();
    stopPlayback();
    const delay = nextReconnectDelayMs(reconnectAttempts);
    emit({ type: "app.reconnecting", reason, attempt: reconnectAttempts + 1, delayMs: delay });
    reconnectAttempts += 1;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = undefined;
      void attemptReconnect();
    }, delay);
  }

  async function attemptReconnect(): Promise<void> {
    if (userStopped || state !== "reconnecting") return;
    teardownSocket();
    let url = options.url;
    let setup = options.setup;
    if (options.remint) {
      try {
        const fresh = await options.remint(resumptionHandle);
        url = fresh.url; setup = fresh.setup;
      } catch (error) {
        // v13.26.40 — classify BEFORE retrying: a rejected API key will
        // never become valid by waiting, so an auth-class refusal stops
        // the supervisor with the honest reason. Everything else (network
        // down, handle rejected) drops the resumption handle so the next
        // attempt goes out as a fresh session — reconnecting beats
        // staying dead, and the state stays honest via app.reconnecting.
        if (isPermanentVoiceError(error)) {
          fail(AUTH_ERROR_MESSAGE, "auth");
          return;
        }
        resumptionHandle = null;
        scheduleReconnect("mint-failed");
        return;
      }
    }
    if (userStopped || state !== "reconnecting") return;
    openSocket(url, setup);
  }

  function openSocket(url: string, setup: Record<string, unknown> | undefined) {
    socket = new WebSocket(url);
    timeout = setTimeout(() => {
      if (everActivated && !userStopped && state !== "stopping" && state !== "closed") {
        teardownSocket();
        scheduleReconnect("setup-timeout");
      } else {
        fail("Gemini Live setup timed out. Please try again.", "timeout");
      }
    }, 25_000);
    socket.onopen = () => {
      socketOpenAt = performance.now();
      if (!options.direct) return;
      if (!setup) return fail("Gemini Live setup configuration is missing", "setup");
      send({ setup });
    };
    socket.onmessage = async ({ data }) => {
      let event: LiveEvent;
      try {
        event = await decodeLiveEvent(data);
      } catch (error) {
        const cause = error instanceof Error ? error.message : "unknown decode failure";
        fail(`Gemini Live response format could not be decoded [${describeFrame(data)}: ${cause}]`, "response-decode");
        return;
      }
      try {
        const handle = resumptionHandleFromEvent(event);
        if (handle) resumptionHandle = handle;
        if (event.goAway && state === "active") {
          // v13.25.13 — the server ends this connection in ~60s: let the
          // current exchange finish briefly, then reconnect WITH the
          // resumption handle instead of dying mid-sentence.
          clearTimeout(goAwayTimer);
          goAwayTimer = setTimeout(() => {
            goAwayTimer = undefined;
            if (state === "active") scheduleReconnect("goaway");
          }, 1200);
        }
        if (event.type === "app.connected") {
          void activate();
          emit(event);
          return;
        }
        if (event.setupComplete) {
          void activate();
          return;
        }
        if (event.type === "app.error") { if (state === "reconnecting") { scheduleReconnect("server-error"); return; } return fail(event.error?.message ?? "Gemini Live connection failed", "relay"); }
        if ("error" in event) { if (state === "reconnecting") { scheduleReconnect("server-rejected"); return; } return fail("Gemini Live rejected the session setup or input", "server-rejected"); }
        if (event.toolCall?.functionCalls?.length) {
          // v7.5: the packaged voice-to-PC bridge — same contract as the dev relay:
          // run each call through ToolInvoke, answer with toolResponse, never echo
          // the raw toolCall. The runtime's policy gate decides what actually runs.
          await runClientToolCalls(event.toolCall.functionCalls);
          return;
        }
        if (event.toolCallCancellation?.ids?.length) {
          for (const id of event.toolCallCancellation.ids) {
            cancelledCalls.add(id);
            while (cancelledCalls.size > 512) {
              const oldest = cancelledCalls.values().next().value;
              if (oldest === undefined) break;
              cancelledCalls.delete(oldest);
            }
          }
          emit(event);
          return;
        }
        // v13.25.3 — utterance boundaries come from LOCAL endpointing on
        // measured PCM, corroborated by documented server activity signals
        // when present. turnComplete marks the end of the MODEL's turn; it
        // says nothing about when the USER stopped speaking, so it no
        // longer resets user aggregates (that was the v13.25.2 defect:
        // response-time silence diluted every emotion mean).
        if (event.serverContent?.interrupted) {
          // Barge-in: finalize a substantial in-progress utterance as
          // interrupted (continuing speech opens a fresh one), then cut
          // playback when the toggle allows (v13.25.1).
          if (utteranceActive && turnAgg.count >= INTERRUPT_FINALIZE_MIN_FRAMES) endUtterance(true);
          if (options.allowInterruption !== false) stopPlayback();
        }
        if (event.serverContent?.activityStart && !utteranceActive) startUtterance(Date.now());
        if (event.serverContent?.activityEnd && utteranceActive) endUtterance(false);
        const parts = event.serverContent?.modelTurn?.parts ?? [];
        for (const part of parts) if (part.inlineData?.data) playPcm(part.inlineData.data);
        emit(event);
      } catch (error) {
        const cause = error instanceof Error && error.message ? error.message : "unknown processing failure";
        fail(`Gemini Live message could not be processed [${cause}]`, "response-process");
      }
    };
    socket.onerror = () => {
      if (everActivated && !userStopped && state !== "stopping" && state !== "closed") scheduleReconnect("socket-error");
      else fail("Could not connect to the Gemini Live server", "socket");
    };
    socket.onclose = (event: CloseEvent) => {
      if (userStopped || state === "stopping" || state === "closed") return;
      // v13.26.40 VOICE-01 — a permanent-refusal close code (1008/4401/
      // 4403) is NOT a network drop: waiting and retrying it forever would
      // caption "reconnecting" over a dead key. Fail once, honestly.
      if (PERMANENT_CLOSE_CODES.has(event.code)) {
        fail(AUTH_ERROR_MESSAGE, "auth");
        return;
      }
      if (everActivated) scheduleReconnect("socket-closed");
      else fail("The Gemini Live connection closed", "socket");
    };
  }

  async function start() {
    startT0 = performance.now();
    try {
      if (!navigator.mediaDevices?.getUserMedia) { permissionState = "unavailable"; throw new Error("This browser does not support microphone access"); }
      const AudioContextCtor = window.AudioContext;
      if (!AudioContextCtor) throw new Error("This browser does not support live audio playback");
      // v13.25.13 — run the context AT the 16 kHz Gemini expects: the
      // browser resamples properly instead of our box-average downsample
      // (which aliases highs into mud — a real mishearing contributor).
      // Hosts that refuse 16 kHz fall back to the device rate + downsample.
      try {
        context = new AudioContextCtor({ sampleRate: TARGET_RATE });
      } catch {
        context = new AudioContextCtor();
      }
      await context.resume();
      // v13.25.1 — Settings → Voice output device: route playback there when
      // the host supports AudioContext.setSinkId (Chromium/WebView2 feature-
      // detected; absence or rejection keeps the system default silently).
      const wantedOutput = (options.outputDeviceId ?? '').trim();
      if (wantedOutput) {
        const sinkable = context as AudioContext & { setSinkId?: (id: string) => Promise<void> };
        if (typeof sinkable.setSinkId === 'function') {
          try { await sinkable.setSinkId(wantedOutput); }
          catch {
            // v13.25.2 — never silently claim the picked speaker is active:
            // playback fell back to the system default, say so (pill + diagnostics).
            outputFellBack = true;
            emit({ type: 'app.device.fallback', reason: 'output-device-failed' } as LiveEvent);
          }
        } else {
          outputUnsupported = true;
          outputFellBack = true;
          emit({ type: 'app.device.fallback', reason: 'output-device-unsupported' } as LiveEvent);
        }
      }
      // v13.25.1 — Settings → Voice input device: exact constraint first; a
      // missing/unplugged device (Overconstrained/NotFound) falls back to the
      // system default AND says so (app.device.fallback → voice pill detail),
      // never a silent wrong-mic session.
      const wantedInput = (options.inputDeviceId ?? '').trim();
      // v13.25.13: AGC explicit (was host-default) — a quiet laptop mic otherwise arrives too low for STT.
      const baseAudio: MediaTrackConstraints = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
      // v13.25.7 — acquire the microphone WITHOUT awaiting it here: the
      // WebSocket handshake (TLS + setupComplete) runs concurrently, so a
      // slow mic/warmup no longer serializes ahead of the network setup.
      // activate() awaits this promise before connectMicrophone(); a
      // rejection is routed to failStartup exactly like the old outer catch,
      // and a stop pressed mid-acquisition stops the late tracks quietly.
      micPromise = (async (): Promise<MediaStream> => {
        let acquired: MediaStream;
        try {
          acquired = await navigator.mediaDevices.getUserMedia({
            audio: wantedInput ? { ...baseAudio, deviceId: { exact: wantedInput } } : baseAudio,
          });
        } catch (micErr) {
          const name = (micErr as { name?: string } | null)?.name ?? '';
          if (wantedInput && (name === 'OverconstrainedError' || name === 'NotFoundError')) {
            acquired = await navigator.mediaDevices.getUserMedia({ audio: baseAudio });
            inputFellBack = true;
            emit({ type: 'app.device.fallback', reason: 'input-device-missing' } as LiveEvent);
          } else {
            throw micErr;
          }
        }
        permissionState = "granted";
        micReadyAt = performance.now();
        // v13.25.2 — unplug/plug during a session is reported (applies next
        // START); the running stream is never silently re-routed.
        deviceChangeHandler = () => { emit({ type: "app.device.changed" } as LiveEvent); };
        try { navigator.mediaDevices?.addEventListener?.("devicechange", deviceChangeHandler); } catch { /* older hosts */ }
        if (muted) acquired.getAudioTracks().forEach((track) => { track.enabled = false; });
        if (state !== "starting") {
          acquired.getAudioTracks().forEach((track) => track.stop());
          throw new Error("voice start cancelled before the microphone opened");
        }
        return acquired;
      })();
      micPromise.catch((micErr) => { if (state === "starting") failStartup(micErr); });
      openSocket(options.url, options.setup);
    } catch (error) {
      failStartup(error);
    }
  }
  function stop() {
    if (state === "stopping" || state === "closed") return;
    userStopped = true;
    clearTimeout(reconnectTimer); clearTimeout(goAwayTimer);
    state = "stopping";
    emit({ type: "app.stopping" });
    send({ realtimeInput: { audioStreamEnd: true } });
    release();
  }
  function setMuted(value: boolean) {
    // v13.26.40 UI-01 — mute is also accepted while "reconnecting": the
    // flag is consulted on every captured frame, so a mute pressed during
    // an outage takes effect the moment the socket returns instead of
    // being silently dropped.
    if (state !== "starting" && state !== "active" && state !== "reconnecting") return false;
    muted = value;
    stream?.getAudioTracks().forEach((track) => { track.enabled = !muted; });
    if (muted) { inputLevelSm = 0; lastRms = 0; lastPeak = 0; discardUtterance(); }
    emitMeasured(true);
    return true;
  }
  async function resumePlayback() {
    if (!context || state !== "active") return;
    try { await context.resume(); emit({ type: "app.playback.resumed" }); }
    catch { emit({ type: "app.playback.blocked" }); }
  }
  function interrupt() {
    stopPlayback();
  }
  /**
   * v13.25.2 — per-turn emotion guidance. Docs-verified (2026-12-20): on
   * Gemini 3.8 Live / 4 Live / Live 1 over BidiGenerateContent, a
   * `contextUpdate` WS message replaces the system instruction for the rest
   * of the session and is processed in stream order — tools untouched when
   * the field is omitted. Older models (2.5/3.1) do NOT support it, so the
   * caller gates on the model and this stays a no-op there (the startup
   * hint still applied). Identical text is never resent (each update
   * invalidates the prefix cache server-side).
   */
  function updateEmotionInstruction(instruction: string): boolean {
    if (!options.supportsContextUpdate) return false;
    if (socket?.readyState !== WebSocket.OPEN) return false;
    if (state !== "active" && state !== "starting") return false;
    const text = instruction.slice(0, 8000);
    if (!text || text === activeEmotionInstruction) return false;
    activeEmotionInstruction = text;
    send({ contextUpdate: { systemInstruction: { parts: [{ text }] } } });
    return true;
  }
  return { start, stop, setMuted, resumePlayback, interrupt, updateEmotionInstruction };
}
