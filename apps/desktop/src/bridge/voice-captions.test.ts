/**
 * v13.1 — live voice captions (the Web Speech API interim-results idea, applied
 * to AURA's Gemini Live engine): while you speak — Bangla or English — the UI
 * shows your own words being understood, and AURA's spoken reply as text.
 * `describeVoiceEvent` is pure, so the whole mapping is pinned here.
 */
import { describe, expect, it } from 'vitest';
import { describeVoiceEvent } from './VoiceEngine';
import type { LiveEvent } from '../features/voice/use-live-voice';

describe('live voice captions', () => {
  it('shows what AURA heard — including Bangla — as a caption while listening', () => {
    const out = describeVoiceEvent({
      type: 'server.content',
      serverContent: { inputTranscription: { text: '  গান চালাও ভাই  ' } },
    } as LiveEvent);
    expect(out?.patch.state).toBe('listening');
    expect(out?.patch.detail).toBe('Heard: “গান চালাও ভাই”');
    // v13.25.2 — NO fabricated level: heights come only from real PCM
    // measurement events (app.audio.measured), never from caption events.
    expect((out as { level?: unknown }).level).toBeUndefined();
  });

  it('shows what AURA is saying as a caption while speaking', () => {
    const out = describeVoiceEvent({
      type: 'server.content',
      serverContent: { outputTranscription: { text: 'Playing your song now' } },
    } as LiveEvent);
    expect(out?.patch.state).toBe('speaking');
    expect(out?.patch.detail).toBe('Speaking: “Playing your song now”');
  });

  it('keeps the plain statuses when there is no transcript text', () => {
    expect(describeVoiceEvent({ type: 'app.connected' } as LiveEvent)?.patch.detail).toBe('Listening.');
    expect(describeVoiceEvent({
      type: 'server.content', serverContent: { modelTurn: { parts: [{ inlineData: {} }] } },
    } as LiveEvent)?.patch.detail).toBe('Speaking.');
    expect(describeVoiceEvent({ type: 'app.closed' } as LiveEvent)?.patch.detail).toBe('Voice is off.');
  });

  it('bounds very long transcripts so the panel never floods', () => {
    const long = 'x'.repeat(500);
    const out = describeVoiceEvent({
      type: 'server.content', serverContent: { inputTranscription: { text: long } },
    } as LiveEvent);
    expect((out?.patch.detail ?? '').length).toBeLessThanOrEqual('Heard: “”'.length + 140);
  });

  it('never invents a status for events it does not know', () => {
    expect(describeVoiceEvent({ type: 'usage.metadata' } as LiveEvent)).toBeNull();
  });
});
