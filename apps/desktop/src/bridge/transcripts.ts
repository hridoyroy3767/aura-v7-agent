/**
 * v13.12 — the VOICE side of the Transcript Manager (the user's spec: one
 * event pipeline for STT + LLM streaming + TTS — not a second chat system).
 *
 * Gemini Live hands us both sides of the conversation:
 *   • serverContent.inputTranscription  → the user's words, partial while they
 *     speak (Bangla/English/mixed) — mirrored into the chat draft box,
 *   • serverContent.outputTranscription → AURA's reply as it is SPOKEN by the
 *     native Live audio (this engine IS the TTS — the repo audit found no
 *     separate TTS anywhere), cumulative deltas → the streaming chat bubble,
 *   • serverContent.turnComplete        → finalize both sides EXACTLY once,
 *     in the same order: user message, then assistant message.
 * Interruption (barge-in) finalizes the partials as-is — what was heard and
 * what was spoken stays on screen; nothing is duplicated, nothing is lost.
 *
 * Frames ride the existing 'voice' channel to the gen1 Transcript Manager
 * (`gen1/lib/transcript.ts`), which owns dedupe, the store, and persistence.
 */
import { emit } from './events';

export interface VoiceTranscriptFrame {
  type: 'transcript';
  role: 'user' | 'assistant';
  text: string;
  final: boolean;
  interrupted?: boolean;
}

let lastUser = '';
let lastAssistant = '';
let emittedUserPartial = '';
let emittedAssistantPartial = '';

/** A new voice session starts with a clean slate. */
export function resetVoiceTranscripts(): void {
  lastUser = '';
  lastAssistant = '';
  emittedUserPartial = '';
  emittedAssistantPartial = '';
}

function emitFrame(role: 'user' | 'assistant', text: string, final: boolean,
                   interrupted?: boolean): void {
  emit('voice', { type: 'transcript', role, text, final,
                  ...(interrupted ? { interrupted: true } : {}) } satisfies VoiceTranscriptFrame);
}

/** Feed one Live event; emits at most one partial frame per changed text. */
export function feedVoiceTranscript(event: { serverContent?: {
  inputTranscription?: { text?: string };
  outputTranscription?: { text?: string };
  turnComplete?: boolean;
  interrupted?: boolean;
} }): void {
  const sc = event.serverContent;
  if (!sc) return;
  const inText = (sc.inputTranscription?.text ?? '').trim();
  const outText = (sc.outputTranscription?.text ?? '').trim();
  if (inText && inText !== lastUser) {
    lastUser = inText;
    if (!sc.turnComplete && inText !== emittedUserPartial) {
      emittedUserPartial = inText;
      emitFrame('user', inText, false);
    }
  }
  if (outText && outText !== lastAssistant) {
    lastAssistant = outText;
    if (outText !== emittedAssistantPartial) {
      emittedAssistantPartial = outText;
      emitFrame('assistant', outText, false);
    }
  }
  // The turn ended — or the user barged in. Either way the partials land as
  // final exactly once (a follow-up turnComplete finds empty buffers → no dup).
  if (sc.turnComplete || sc.interrupted) finalizeVoiceTranscripts(sc.interrupted === true);
}

/** The turn is over (or was interrupted): land both sides as final, once. */
export function finalizeVoiceTranscripts(interrupted = false): void {
  if (lastUser) {
    emitFrame('user', lastUser, true, interrupted);
    lastUser = '';
    emittedUserPartial = '';
  }
  if (lastAssistant) {
    emitFrame('assistant', lastAssistant, true, interrupted);
    lastAssistant = '';
    emittedAssistantPartial = '';
  }
}
