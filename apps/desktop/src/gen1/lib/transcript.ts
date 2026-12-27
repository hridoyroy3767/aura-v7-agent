/**
 * v13.12 — the Transcript Manager (the user's spec): ONE event pipeline that
 * connects STT + the chat + TTS — explicitly NOT a second chat system.
 *
 * Frames arrive from the voice engine over the existing 'voice' channel
 * (`bridge/transcripts.ts` → shim `wireVoice`):
 *   • user partial      → the SAME chat draft box typed chat uses (live while
 *                         you speak, Bangla/English/mixed),
 *   • user final        → the SAME gen1 `store.messages` user bubble, flagged
 *                         `voice: true` (a small "voice" tag in the UI), draft
 *                         cleared — never duplicated, never a second list,
 *   • assistant partial → the SAME messages array, streaming into one assistant
 *                         bubble while the native Live audio speaks it (the
 *                         engine's outputTranscription IS the spoken text),
 *   • assistant final   → the bubble freezes with exactly what was spoken;
 *                         persistence goes through the save-only
 *                         POST /v1/transcript into the SAME bridge message
 *                         store the typed chat writes — so history, the
 *                         sidebar, and the model's context all see ONE
 *                         conversation. No model call: the answer was already
 *                         spoken.
 *
 * Turn guards live here: a turn's final lands exactly once no matter how many
 * partial frames or turn boundaries arrive.
 */
import { store, streamVoice, finalizeVoice, type ChatMsg } from './store';

export interface TranscriptFrame {
  type: 'transcript';
  role: 'user' | 'assistant';
  text: string;
  final: boolean;
  interrupted?: boolean;
}

/** Per-turn guards — reset when a side has finalized (or a side never spoke). */
let userFinalized = false;
let assistantFinalized = false;

function activeConversation(): string {
  const s = store.get();
  if (s.conversationId) return s.conversationId;
  const id = 'c' + Math.random().toString(36).slice(2, 11);
  store.set({ conversationId: id });
  return id;
}

/** Save-only: the same bridge store `/chat` writes, without a model call. */
function persist(role: 'user' | 'assistant', content: string): void {
  if (!content.trim()) return;
  void fetch('/v1/transcript', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ role, content, conversation_id: activeConversation() }),
  }).catch(() => { /* history is best-effort; the on-screen turn already landed */ });
}

export function handleTranscript(f: TranscriptFrame): void {
  const text = (f.text ?? '').trim();
  if (f.role === 'user') {
    if (!f.final) {
      userFinalized = false;                // a new utterance began — guards reopen
      if (text) store.set({ chatDraft: text });   // live partial in the input box
      return;
    }
    if (userFinalized || !text) return;     // duplicate final for this turn
    userFinalized = true;
    const um: ChatMsg = { id: 'u' + Date.now(), role: 'user', content: text, voice: true };
    store.set({ messages: [...store.get().messages, um], chatDraft: '' });
    persist('user', text);
    return;
  }

  // assistant — the spoken reply, streamed into its own bubble.
  if (!f.final) {
    assistantFinalized = false;             // a new reply began — guards reopen
    streamVoice(text);
    return;
  }
  if (assistantFinalized) return;           // duplicate final for this turn
  assistantFinalized = true;
  finalizeVoice(text, f.interrupted === true);
  persist('assistant', text);
}

/** Called on a fresh voice session: clear guards so the next turn can land.
 *  v13.25.14: also drop any stale streaming flag — after a reconnect/reset
 *  the next reply must push its OWN bubble, never replace an old one. */
export function resetTranscriptTurn(): void {
  userFinalized = false;
  assistantFinalized = false;
  store.set({ voiceStreaming: false });
}
