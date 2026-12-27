import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { subscribe } from './events';
import {
  feedVoiceTranscript,
  finalizeVoiceTranscripts,
  resetVoiceTranscripts,
  type VoiceTranscriptFrame,
} from './transcripts';

/**
 * v13.25.14 FIELD FIX pins — the user's chat box showed ONLY his own words;
 * AURA's spoken replies never appeared as bubbles. Root causes: (1) Gemini
 * streams outputTranscription as FRAGMENTS and the bridge treated each piece
 * as the full text (only the last fragment survived); (2) the user bubble
 * finalized at turnComplete, AFTER the assistant bubble was already created
 * by the first fragment — replies landed above their commands. These tests
 * pin the bridge contract: pieces accumulate, and the user side finalizes
 * the moment the reply begins.
 */
describe('bridge voice transcripts (v13.25.14)', () => {
  let frames: VoiceTranscriptFrame[] = [];
  let off: (() => void) | undefined;

  beforeEach(() => {
    resetVoiceTranscripts();
    frames = [];
    off = subscribe('voice', (frame) => {
      const data = JSON.parse(frame.data) as VoiceTranscriptFrame;
      if (data.type === 'transcript') frames.push(data);
    });
  });

  afterEach(() => { off?.(); off = undefined; resetVoiceTranscripts(); });

  const out = (text: string) => feedVoiceTranscript({ serverContent: { outputTranscription: { text } } });
  const inp = (text: string) => feedVoiceTranscript({ serverContent: { inputTranscription: { text } } });
  const turnDone = () => feedVoiceTranscript({ serverContent: { turnComplete: true } });
  const assistantPartials = () => frames.filter((f) => f.role === 'assistant' && !f.final).map((f) => f.text);

  it('accumulates streamed output FRAGMENTS into the full reply', () => {
    inp('ক্রোম খোলো');
    out('ঠিক আছে,');
    out(' আমি খুলছি');
    out('।');
    expect(assistantPartials()).toEqual([
      'ঠিক আছে,',
      'ঠিক আছে, আমি খুলছি',
      'ঠিক আছে, আমি খুলছি।',
    ]);
    turnDone();
    const fin = frames.filter((f) => f.role === 'assistant' && f.final);
    expect(fin).toHaveLength(1);
    expect(fin[0]?.text).toBe('ঠিক আছে, আমি খুলছি।');
  });

  it('accepts a CUMULATIVE snapshot without appending it onto itself', () => {
    out('Hello');
    out('Hello world');
    expect(assistantPartials()).toEqual(['Hello', 'Hello world']);
    turnDone();
    expect(frames.filter((f) => f.role === 'assistant' && f.final)[0]?.text).toBe('Hello world');
  });

  it('finalizes the USER side the moment the reply begins (bubble order)', () => {
    inp('খোলো');
    inp('খোলো ক্রোম');
    out('খুলছি');
    const seq = frames.map((f) => `${f.role}:${f.final ? 'F' : 'p'}:${f.text}`);
    expect(seq).toEqual([
      'user:p:খোলো',
      'user:p:খোলো ক্রোম',
      'user:F:খোলো ক্রোম',      // user bubble lands BEFORE the assistant bubble
      'assistant:p:খুলছি',
    ]);
    turnDone();
    const finals = frames.filter((f) => f.final).map((f) => `${f.role}:${f.text}`);
    expect(finals).toEqual(['user:খোলো ক্রোম', 'assistant:খুলছি']);   // exactly once each
  });

  it('an unprompted greeting emits no user frame', () => {
    out('হ্যালো');
    turnDone();
    expect(frames.every((f) => f.role === 'assistant')).toBe(true);
    expect(frames.filter((f) => f.final)).toHaveLength(1);
  });

  it('barge-in finalizes the reply interrupted, with the accumulated text', () => {
    inp('একটা গান');
    out('কোন গানটা');      // user side already finalized here (reply began)
    out(' শুনবে?');
    feedVoiceTranscript({ serverContent: { interrupted: true } });
    const uFin = frames.find((f) => f.role === 'user' && f.final);
    const aFin = frames.find((f) => f.role === 'assistant' && f.final);
    expect(uFin?.text).toBe('একটা গান');
    expect(uFin?.interrupted).toBeUndefined();   // the user was NOT cut off
    expect(aFin?.text).toBe('কোন গানটা শুনবে?');
    expect(aFin?.interrupted).toBe(true);        // the reply was
    // buffers cleared: a late duplicate turnComplete emits nothing more
    const n = frames.length;
    turnDone();
    finalizeVoiceTranscripts(true);
    expect(frames).toHaveLength(n);
  });
});
