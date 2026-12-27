/**
 * v13.12 — the VOICE side of the Transcript Manager (the user's spec: one
 * event pipeline for STT + LLM streaming + TTS — not a second chat system).
 *
 * Gemini Live hands us both sides of the conversation:
 *   • serverContent.inputTranscription  → the user's words, partial while they
 *     speak (Bangla/English/mixed) — mirrored into the chat draft box,
 *   • serverContent.outputTranscription → AURA's reply as it is SPOKEN by the
 *     native Live audio (this engine IS the TTS — the repo audit found no
 *     separate TTS anywhere). Google streams this as FRAGMENTS during the
 *     reply (their sample prints each response's text as it arrives), so the
 *     bridge ACCUMULATES the pieces into the full-so-far text — a cumulative
 *     snapshot (text starting with everything already accumulated) is still
 *     accepted as a snapshot, never appended onto itself.
 *   • serverContent.turnComplete        → finalize both sides EXACTLY once,
 *     in the same order: user message, then assistant message.
 *
 * v13.25.14 FIELD FIX — two defects made AURA's spoken replies invisible in
 * the chat box while the user's own words showed fine:
 *   1. ORDER. The user bubble used to finalize only at turnComplete, but the
 *      assistant bubble is created by the FIRST output fragment — i.e.
 *      BEFORE the user bubble existed — so every reply landed ABOVE the
 *      command it answered. Now the user's side finalizes the moment the
 *      model's first output piece arrives (the user turn is demonstrably
 *      over at that point), so bubbles land user → assistant, every turn.
 *   2. FRAGMENTS. Treating each output piece as the full text kept only the
 *      LAST fragment ("…কাজ করেছে।") in the bubble. Pieces are now joined
 *      (with a space where the join needs one, never before punctuation).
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
let emittedUserPartial = '';
let lastAssistantRaw = '';
let assistantText = '';
let emittedAssistantPartial = '';

/** A new voice session starts with a clean slate. */
export function resetVoiceTranscripts(): void {
  lastUser = '';
  emittedUserPartial = '';
  lastAssistantRaw = '';
  assistantText = '';
  emittedAssistantPartial = '';
}

function emitFrame(role: 'user' | 'assistant', text: string, final: boolean,
                   interrupted?: boolean): void {
  emit('voice', { type: 'transcript', role, text, final,
                  ...(interrupted ? { interrupted: true } : {}) } satisfies VoiceTranscriptFrame);
}

/** Join one streamed fragment onto the accumulated reply text. */
function joinFragment(prev: string, frag: string): string {
  if (!prev) return frag;
  if (/^[.,!?;:।…»")\]]/.test(frag)) return prev + frag;      // punctuation hugs
  if (prev.endsWith(' ') || frag.startsWith(' ')) return prev + frag;
  return prev + ' ' + frag;
}

/** Land the user's side as final (once) — called at turn end, barge-in, or
 *  the moment the model's reply begins (which proves the user finished). */
function finalizeUser(interrupted = false): void {
  if (!lastUser) return;
  emitFrame('user', lastUser, true, interrupted);
  lastUser = '';
  emittedUserPartial = '';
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
  if (outText && outText !== lastAssistantRaw) {
    lastAssistantRaw = outText;
    // The reply has begun — the user's turn is over. Finalize THEIR side
    // first so its bubble precedes the assistant bubble this piece creates.
    finalizeUser(sc.interrupted === true);
    assistantText = assistantText && !outText.startsWith(assistantText)
      ? joinFragment(assistantText, outText)     // streamed fragment → append
      : outText;                                  // first piece / cumulative snapshot
    if (assistantText !== emittedAssistantPartial) {
      emittedAssistantPartial = assistantText;
      emitFrame('assistant', assistantText, false);
    }
  }
  // The turn ended — or the user barged in. Either way the partials land as
  // final exactly once (a follow-up turnComplete finds empty buffers → no dup).
  if (sc.turnComplete || sc.interrupted) finalizeVoiceTranscripts(sc.interrupted === true);
}

/** The turn is over (or was interrupted): land both sides as final, once. */
export function finalizeVoiceTranscripts(interrupted = false): void {
  finalizeUser(interrupted);
  if (assistantText) {
    emitFrame('assistant', assistantText, true, interrupted);
    lastAssistantRaw = '';
    assistantText = '';
    emittedAssistantPartial = '';
  }
}
