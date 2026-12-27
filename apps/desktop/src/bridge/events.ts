/**
 * The event bus behind the SSE shim — one place that emits the four stream
 * types the reference App listens for (`conversation`, `generation`, `notification`,
 * `panel`), unnamed `message` log frames, and the voice stream frames.
 */
type Handler = (event: { data: string }) => void;

const channels = new Map<string, Set<Handler>>();

export function subscribe(channel: string, handler: Handler): () => void {
  if (!channels.has(channel)) channels.set(channel, new Set());
  channels.get(channel)!.add(handler);
  return () => {
    channels.get(channel)?.delete(handler);
  };
}

export function emit(channel: string, data: unknown): void {
  const frame = { data: typeof data === 'string' ? data : JSON.stringify(data) };
  for (const handler of channels.get(channel) ?? []) {
    try {
      handler(frame);
    } catch {
      /* one bad listener never blocks the rest of the stream */
    }
  }
}

export function emitLog(entry: { id: string; time: string; subsystem: string; level: string; message: string }): void {
  emit('events', entry); // the EventSource `onmessage` channel
}

export function emitConversation(): void {
  emit('events:conversation', {});
}

export function emitGeneration(phase: 'start' | 'delta' | 'end', session_id: string, text = ''): void {
  emit('events:generation', { phase, session_id, text });
}

export function emitNotification(notice: { title: string; body: string; quiet?: boolean }): void {
  emit('events:notification', notice);
}

/** Bridge → engine control channel (VoiceEngine.tsx drives the real Live socket). */
export function emitVoiceCommand(action: 'start' | 'stop' | 'mute' | 'interrupt' | 'ptt', payload: Record<string, unknown>): void {
  emit('voice:cmd', { action, ...payload });
}

export function emitVoiceState(state: Record<string, unknown>): void {
  emit('voice', { type: 'state', ...state });
}

export function emitVoiceLevel(levelIn: number, levelOut: number): void {
  emit('voice', { type: 'level', in: levelIn, out: levelOut });
}

/** v13.25.2 — real measured-audio stats from the engine (cumulative mic
    frame counter, turn aggregates, device/session diagnostics). The shim
    turns this into System Status + the emotion feature payload; kept as
    data-only frames, never raw audio. */
export function emitVoiceAudioStats(stats: Record<string, unknown>): void {
  emit('voice', { type: 'audioStats', ...stats });
}
