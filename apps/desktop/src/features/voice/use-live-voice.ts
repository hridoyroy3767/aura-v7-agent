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
  };
  toolCall?: { functionCalls?: Array<{ id?: string; name?: string; args?: Record<string, unknown> }> };
  toolCallCancellation?: { ids?: string[] };
  [key: string]: unknown;
};

type LiveState = {
  status: "idle" | "connecting" | "connected" | "stopping" | "closed";
  error: string | null;
  muted: boolean;
  playbackBlocked: boolean;
};

const initialState: LiveState = { status: "idle", error: null, muted: false, playbackBlocked: false };

export function useLiveVoice(options: { url?: string; invokeTool?: (verb: string, args: Record<string, unknown>) => Promise<unknown>; onEvent?: (event: LiveEvent) => void | Promise<void> } = {}) {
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
    allowInterruption?: boolean }) => {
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
      invokeTool: latest.current.invokeTool, onEvent(event) {
      if (!mounted.current || controller.current !== voice) return;
      if (event.type === "app.connected") setCall((p) => ({ ...p, status: "connected" }));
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
  return { ...call, audioRef, start, stop, setMuted, resumePlayback, interrupt };
}

type VoiceOptions = { url: string; direct?: boolean; setup?: Record<string, unknown>; muted?: boolean; onEvent: (event: LiveEvent) => void;
  inputDeviceId?: string | null; outputDeviceId?: string | null; allowInterruption?: boolean;
  /** v7.5: packaged voice-to-PC bridge. A model `toolCall` runs through here — the
   *  caller wires it to the runtime's `ToolInvoke` IPC op (untrusted path; every
   *  ALLOW verb executes on the spoken instruction since v13.16 — there is no
   *  approval step — and the runtime returns the real result). Missing → every
   *  call answers with an honest error, never a fake
   *  success and never a silent hang. */
  invokeTool?: (verb: string, args: Record<string, unknown>) => Promise<unknown> };
const TARGET_RATE = 16_000;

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
  let state: "starting" | "active" | "stopping" | "closed" = "starting";
  let socket: WebSocket | undefined;
  let stream: MediaStream | undefined;
  let context: AudioContext | undefined;
  let processor: ScriptProcessorNode | undefined;
  let source: MediaStreamAudioSourceNode | undefined;
  let muteNode: GainNode | undefined;
  let timeout: ReturnType<typeof setTimeout> | undefined;
  let muted = options.muted === true;
  let nextPlayTime = 0;
  const playing = new Set<AudioBufferSourceNode>();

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
  }
  function release() {
    if (state === "closed") return;
    state = "closed";
    clearTimeout(timeout);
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
      if (state !== "active" || muted) return;
      const pcm = downsample(inputBuffer.getChannelData(0), context!.sampleRate);
      if (pcm.length) send({ realtimeInput: { audio: { data: pcmBase64(pcm), mimeType: "audio/pcm;rate=16000" } } });
    };
    source.connect(processor);
    processor.connect(muteNode);
    muteNode.connect(context.destination);
  }
  function activate() {
    if (state !== "starting") return;
    state = "active";
    clearTimeout(timeout);
    connectMicrophone();
    send({ realtimeInput: { text: "Start the conversation naturally. Greet the user briefly and ask how you can help. Speak in the language the user uses." } });
    emit({ type: "app.connected" });
  }

  async function start() {
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("This browser does not support microphone access");
      const AudioContextCtor = window.AudioContext;
      if (!AudioContextCtor) throw new Error("This browser does not support live audio playback");
      context = new AudioContextCtor();
      await context.resume();
      // v13.25.1 — Settings → Voice output device: route playback there when
      // the host supports AudioContext.setSinkId (Chromium/WebView2 feature-
      // detected; absence or rejection keeps the system default silently).
      const wantedOutput = (options.outputDeviceId ?? '').trim();
      if (wantedOutput) {
        const sinkable = context as AudioContext & { setSinkId?: (id: string) => Promise<void> };
        if (typeof sinkable.setSinkId === 'function') {
          try { await sinkable.setSinkId(wantedOutput); } catch { /* device gone — default output */ }
        }
      }
      // v13.25.1 — Settings → Voice input device: exact constraint first; a
      // missing/unplugged device (Overconstrained/NotFound) falls back to the
      // system default AND says so (app.device.fallback → voice pill detail),
      // never a silent wrong-mic session.
      const wantedInput = (options.inputDeviceId ?? '').trim();
      const baseAudio: MediaTrackConstraints = { echoCancellation: true, noiseSuppression: true };
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: wantedInput ? { ...baseAudio, deviceId: { exact: wantedInput } } : baseAudio,
        });
      } catch (micErr) {
        const name = (micErr as { name?: string } | null)?.name ?? '';
        if (wantedInput && (name === 'OverconstrainedError' || name === 'NotFoundError')) {
          stream = await navigator.mediaDevices.getUserMedia({ audio: baseAudio });
          emit({ type: 'app.device.fallback', reason: 'input-device-missing' } as LiveEvent);
        } else {
          throw micErr;
        }
      }
      if (muted) stream.getAudioTracks().forEach((track) => { track.enabled = false; });
      if (state !== "starting") return release();
      socket = new WebSocket(options.url);
      timeout = setTimeout(() => fail("Gemini Live setup timed out. Please try again.", "timeout"), 25_000);
      socket.onopen = () => {
        if (!options.direct) return;
        if (!options.setup) return fail("Gemini Live setup configuration is missing", "setup");
        send({ setup: options.setup });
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
          if (event.type === "app.connected") {
            activate();
            emit(event);
            return;
          }
          if (event.setupComplete) {
            activate();
            return;
          }
          if (event.type === "app.error") return fail(event.error?.message ?? "Gemini Live connection failed", "relay");
          if ("error" in event) return fail("Gemini Live rejected the session setup or input", "server-rejected");
          if (event.toolCall?.functionCalls?.length) {
            // v7.5: the packaged voice-to-PC bridge — same contract as the dev relay:
            // run each call through ToolInvoke, answer with toolResponse, never echo
            // the raw toolCall. The runtime's policy gate decides what actually runs.
            await runClientToolCalls(event.toolCall.functionCalls);
            return;
          }
          if (event.toolCallCancellation?.ids?.length) {
            for (const id of event.toolCallCancellation.ids) cancelledCalls.add(id);
            emit(event);
            return;
          }
          // v13.25.1 — barge-in toggle: ON (default) the server's interrupt cuts
          // playback instantly; OFF the current answer plays to its end.
          if (event.serverContent?.interrupted && options.allowInterruption !== false) stopPlayback();
          const parts = event.serverContent?.modelTurn?.parts ?? [];
          for (const part of parts) if (part.inlineData?.data) playPcm(part.inlineData.data);
          emit(event);
        } catch (error) {
          const cause = error instanceof Error && error.message ? error.message : "unknown processing failure";
          fail(`Gemini Live message could not be processed [${cause}]`, "response-process");
        }
      };
      socket.onerror = () => fail("Could not connect to the Gemini Live server", "socket");
      socket.onclose = () => { if (state !== "stopping" && state !== "closed") fail("The Gemini Live connection closed", "socket"); };
    } catch (error) {
      fail(error instanceof Error ? error.message : "Microphone startup failed", "startup");
    }
  }
  function stop() {
    if (state === "stopping" || state === "closed") return;
    state = "stopping";
    emit({ type: "app.stopping" });
    send({ realtimeInput: { audioStreamEnd: true } });
    release();
  }
  function setMuted(value: boolean) {
    if (state !== "starting" && state !== "active") return false;
    muted = value;
    stream?.getAudioTracks().forEach((track) => { track.enabled = !muted; });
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
  return { start, stop, setMuted, resumePlayback, interrupt };
}
