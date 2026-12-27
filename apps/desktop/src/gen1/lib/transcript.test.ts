import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * v13.12 — the Transcript Manager: ONE pipeline for STT + chat + TTS, no
 * second chat system, no duplicated turns.
 */
describe('Transcript Manager (v13.12)', () => {
  beforeEach(async () => {
    const { store } = await import('./store');
    store.set({ messages: [], chatDraft: '', conversationId: 'c-test',
                voiceStreaming: false, sending: false });
    const t = await import('./transcript');
    t.resetTranscriptTurn();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({}) }));
  });

  const f = (role: 'user' | 'assistant', text: string, final: boolean, interrupted?: boolean) =>
    ({ type: 'transcript' as const, role, text, final, interrupted });

  it('shows the user partial live in the SAME chat draft box', async () => {
    const { handleTranscript } = await import('./transcript');
    const { store } = await import('./store');
    handleTranscript(f('user', 'কমান্ডটা', false));
    handleTranscript(f('user', 'কমান্ডটা করো', false));
    expect(store.get().chatDraft).toBe('কমান্ডটা করো');
  });

  it('lands the user final as ONE voice-tagged bubble and clears the draft', async () => {
    const { handleTranscript } = await import('./transcript');
    const { store } = await import('./store');
    handleTranscript(f('user', 'open notepad', false));
    handleTranscript(f('user', 'open notepad', true));
    handleTranscript(f('user', 'open notepad', true)); // duplicate final
    const msgs = store.get().messages;
    expect(msgs).toHaveLength(1);
    expect(msgs[0]?.role).toBe('user');
    expect(msgs[0]?.voice).toBe(true);
    expect(store.get().chatDraft).toBe('');
    expect(vi.mocked(fetch)).toHaveBeenCalledWith('/v1/transcript',
      expect.objectContaining({ method: 'POST' }));
  });

  it('reopens the guards when the next utterance begins', async () => {
    const { handleTranscript } = await import('./transcript');
    const { store } = await import('./store');
    handleTranscript(f('user', 'turn one', true));
    handleTranscript(f('user', 'turn two', false));
    expect(store.get().chatDraft).toBe('turn two');
    handleTranscript(f('user', 'turn two', true));
    expect(store.get().messages).toHaveLength(2);
  });

  it('streams the spoken reply into ONE assistant bubble (cumulative replace)', async () => {
    const { handleTranscript } = await import('./transcript');
    const { store } = await import('./store');
    handleTranscript(f('assistant', 'Opening', false));
    handleTranscript(f('assistant', 'Opening Notepad for you', false));
    expect(store.get().voiceStreaming).toBe(true);
    const voiceMsgs = store.get().messages.filter((m) => m.role === 'assistant' && m.voice);
    expect(voiceMsgs).toHaveLength(1);
    expect(voiceMsgs[0]?.content).toBe('Opening Notepad for you');
  });

  it('freezes the bubble at the final — exactly what was spoken, once', async () => {
    const { handleTranscript } = await import('./transcript');
    const { store } = await import('./store');
    handleTranscript(f('assistant', 'Done', false));
    handleTranscript(f('assistant', 'Done.', true));
    handleTranscript(f('assistant', 'Done.', true)); // duplicate final
    const voiceMsgs = store.get().messages.filter((m) => m.role === 'assistant' && m.voice);
    expect(voiceMsgs).toHaveLength(1);
    expect(voiceMsgs[0]?.content).toBe('Done.');
    expect(store.get().voiceStreaming).toBe(false);
  });

  it('keeps what was heard and spoken when the turn is interrupted', async () => {
    const { handleTranscript } = await import('./transcript');
    const { store } = await import('./store');
    handleTranscript(f('user', 'partial words', false));
    handleTranscript(f('user', 'partial words', true, true));
    handleTranscript(f('assistant', 'I was saying', false));
    handleTranscript(f('assistant', 'I was saying', true, true));
    expect(store.get().messages.map((m) => m.content)).toEqual(['partial words', 'I was saying']);
  });

  // v13.25.14 FIELD REGRESSION: streamVoice replaced the PREVIOUS turn's
  // finalized assistant bubble instead of pushing a new one per turn — a
  // whole session kept ONE assistant bubble at the first turn's slot
  // (scrolled off-screen), so the user saw only his own words. Frames below
  // arrive in the real bridge order (user final lands before the reply).
  it('two turns land as user/assistant/user/assistant bubbles, in order', async () => {
    const { handleTranscript } = await import('./transcript');
    const { store } = await import('./store');
    handleTranscript(f('user', 'ক্রোম খোলো', false));
    handleTranscript(f('user', 'ক্রোম খোলো', true));
    handleTranscript(f('assistant', 'খুলছি', false));
    handleTranscript(f('assistant', 'খুলছি, একটু অপেক্ষা করো', false));
    handleTranscript(f('assistant', 'খুলছি, একটু অপেক্ষা করো', true));
    handleTranscript(f('user', 'এটা বন্ধ করো', false));
    handleTranscript(f('user', 'এটা বন্ধ করো', true));
    handleTranscript(f('assistant', 'বন্ধ করলাম', false));
    handleTranscript(f('assistant', 'বন্ধ করলাম', true));
    const msgs = store.get().messages;
    expect(msgs.map((m) => `${m.role}:${m.content}`)).toEqual([
      'user:ক্রোম খোলো',
      'assistant:খুলছি, একটু অপেক্ষা করো',
      'user:এটা বন্ধ করো',
      'assistant:বন্ধ করলাম',
    ]);
    expect(msgs.filter((m) => m.role === 'assistant' && m.voice)).toHaveLength(2);
  });

  it('a later reply never overwrites an earlier finalized bubble', async () => {
    const { handleTranscript } = await import('./transcript');
    const { store } = await import('./store');
    handleTranscript(f('assistant', 'first reply', false));
    handleTranscript(f('assistant', 'first reply', true));
    handleTranscript(f('assistant', 'second reply starts', false));
    const voiceMsgs = store.get().messages.filter((m) => m.role === 'assistant' && m.voice);
    expect(voiceMsgs).toHaveLength(2);
    expect(voiceMsgs[0]?.content).toBe('first reply');
    expect(voiceMsgs[1]?.content).toBe('second reply starts');
    expect(store.get().voiceStreaming).toBe(true);
  });

  it('never routes voice turns through the model chat — only /v1/transcript', async () => {
    const { handleTranscript } = await import('./transcript');
    handleTranscript(f('user', 'hello', true));
    handleTranscript(f('assistant', 'hi', false));
    handleTranscript(f('assistant', 'hi', true));
    const urls = vi.mocked(fetch).mock.calls.map((c) => String(c[0]));
    expect(urls.length).toBeGreaterThan(0);
    expect(urls.every((u) => u === '/v1/transcript')).toBe(true);
  });
});

describe('duplicate reply rendering (v13.26.9)', () => {
  it('finalizeVoice drops the chat-rendered copy of the same turn', async () => {
    const { store, finalizeVoice } = await import('./store');
    store.set({ messages: [
      { id: 'u1', role: 'user', content: 'আজকে বাংলায় কত তারিখ?' },
      { id: 'm1', role: 'assistant', content: 'আজ ১৩ পৌষ ১৪৩৩ বঙ্গাব্দ।' },
    ], conversationId: 'c-test', voiceStreaming: false, sending: false });
    finalizeVoice('আজ ১৩ পৌষ ১৪৩৩ বঙ্গাব্দ।', false);
    const msgs = store.get().messages;
    expect(msgs).toHaveLength(2);
    expect(msgs[1]?.voice).toBe(true);
    expect(msgs[1]?.content).toBe('আজ ১৩ পৌষ ১৪৩৩ বঙ্গাব্দ।');
  });

  it('finalizeVoice keeps an identical reply from an EARLIER turn', async () => {
    const { store, finalizeVoice } = await import('./store');
    store.set({ messages: [
      { id: 'u1', role: 'user', content: 'q1' },
      { id: 'm1', role: 'assistant', content: 'একই উত্তর' },
      { id: 'u2', role: 'user', content: 'q2' },
      { id: 'm2', role: 'assistant', content: 'একই উত্তর' },
    ], conversationId: 'c-test', voiceStreaming: false, sending: false });
    finalizeVoice('একই উত্তর', false);
    const msgs = store.get().messages;
    expect(msgs.map((m) => m.id)).toEqual(['u1', 'm1', 'u2', expect.stringMatching(/^a/)]);
  });
});
