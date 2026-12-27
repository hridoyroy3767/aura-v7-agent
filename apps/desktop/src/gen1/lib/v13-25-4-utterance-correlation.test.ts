/**
 * v13.25.11 — transcript↔utterance correlation contract (spec §3).
 *
 * Gemini inputTranscription carries {text} ONLY (no utterance ID), so a
 * match can never be PROVEN from the wire. The honest mechanism: finals
 * arrive in spoken order over the single ordered realtime stream; the
 * engine's muted discards never enter the completed queue; so the OLDEST
 * unconsumed COMPLETED segment (FIFO) is the candidate owner. Live audio
 * is NEVER eligible. Rate plausibility may only REJECT (implausible
 * owners are dropped so they cannot poison later finals). Every attach
 * is labeled matched_inferred_order — inferred, never proven. When no
 * plausible owner exists the payload is text-only (feature keys ABSENT).
 * Residual risks (documented in STATUS.md): split/merge finals degrade
 * to partial/text-only; a never-transcribed head segment can misattach
 * until it expires (10 s) or is rate-rejected; out-of-order finals
 * (S17) attach FIFO — the known limitation of ID-less transcription.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { installGen1Bridge } from './shim';
import { setTransport } from '../../bridge/backend';
import { emit } from '../../bridge/events';
import type { Transport } from '../../lib/ipc';

const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];
const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'MemoryManage' && payload.action === 'emotion_voice') {
      return {
        v: 7, id: 'e', op, ok: true,
        result: { state: { primary: 'sad', confidence: 0.9, strategy: 'comfort', hint: 'H', delivery: 'D', source: 'voice', updated_at: 1, uncertain: false, features_available: { energy: true, variation: true, rate: true, pitch: false, prosody: false } } },
      } as never;
    }
    return { v: 7, id: 'x', op, ok: true, result: { ok: true, configured: false, data: {} } } as never;
  },
};

function bridge() {
  return (window as unknown as { aura: { api(m: string, p: string, b?: unknown): Promise<{ status: number; data: any }> } }).aura;
}
const voiceCalls = () => calls.filter((c) => c.op === 'MemoryManage' && c.payload.action === 'emotion_voice');
const lastPayload = () => voiceCalls()[voiceCalls().length - 1]!.payload;
const flush = () => new Promise((r) => setTimeout(r, 25));
async function audio() { return (await bridge().api('GET', '/v1/status')).data.audio; }

const DIAG = { permission: 'granted', audioContextState: 'running', socketState: 1, endpointing: 'local-hangover', hangoverMs: 1500 };

function emitCompleted(id: number, energy: number, opts: { variation?: number; endedAt?: number; startedAt?: number; interrupted?: boolean; windowSeconds?: number } = {}) {
  const variation = opts.variation ?? 0.1;
  const windowSeconds = opts.windowSeconds ?? 2;
  emit('voice', {
    type: 'audioStats', inputLevel: energy, outputLevel: 0, micFrames: 500,
    lastMicFrameTs: Date.now(), voiceActive: true, rms: 0.07, peak: 0.5,
    turn: { frames: 40, activeFrames: 36, energy, variation, peak: 0.6, windowSeconds },
    utterance: { id, state: 'idle', startedAt: opts.startedAt ?? Date.now() - 2000, frames: 40, activeFrames: 36, energy, variation, peak: 0.6, windowSeconds },
    completedUtterances: [{ id, startedAt: opts.startedAt ?? Date.now() - 2000, endedAt: opts.endedAt ?? Date.now(), interrupted: opts.interrupted ?? false, frames: 40, activeFrames: 36, energy, variation, peak: 0.6, windowSeconds }],
    diagnostics: DIAG,
  });
}

function emitLive(id: number, energy: number, state = 'hangover') {
  emit('voice', {
    type: 'audioStats', inputLevel: energy, outputLevel: 0, micFrames: 600,
    lastMicFrameTs: Date.now(), voiceActive: true, rms: 0.07, peak: 0.5,
    turn: { frames: 24, activeFrames: 20, energy, variation: 0.08, peak: 0.5, windowSeconds: 1.8 },
    utterance: { id, state, startedAt: Date.now() - 1800, frames: 24, activeFrames: 20, energy, variation: 0.08, peak: 0.5, windowSeconds: 1.8 },
    completedUtterances: [],
    diagnostics: DIAG,
  });
}

const TX = (text: string) => emit('voice', { type: 'transcript', role: 'user', text, final: true });

beforeAll(() => { setTransport(stub); installGen1Bridge(); });
beforeEach(() => {
  calls.length = 0;
  window.localStorage.clear();
  emit('voice', { type: 'state', state: 'connecting' });   // session reset: counters + log cleared
});
afterEach(() => { vi.unstubAllGlobals(); });

describe('v13.25.11 correlation contract — FIFO over completed segments', () => {
  it('S1 normal: completed segment matches its final (features + ids + status)', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    const pl = lastPayload();
    expect(pl.text).toBe('আজকে আমার মনটা ভালো নেই');
    expect(pl.energy).toBeCloseTo(0.31, 5);
    expect(pl.correlation_status).toBe('matched_inferred_order');
    expect(pl.utterance_id).toBe(1);
    expect(pl.audio_segment_id).toBe(1);
    expect(pl.transcript_event_id).toBe(1);
    const a = await audio();
    expect(a.corr_last_status).toBe('MATCHED_INFERRED_ORDER');
    expect(a.corr_matched).toBe(1);
    expect(a.corr_completed).toBe(1);
    expect(a.corr_pending).toBe(0);
  });

  it('S2 consecutive utterances each match their own segment', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    emitCompleted(2, 0.55);
    TX('আজকে আমার খুব ভালো লাগছে');
    await flush();
    expect(voiceCalls()).toHaveLength(2);
    expect(voiceCalls()[0]!.payload.utterance_id).toBe(1);
    expect(voiceCalls()[1]!.payload.utterance_id).toBe(2);
    expect(voiceCalls()[1]!.payload.energy).toBeCloseTo(0.55, 5);
    expect((await audio()).corr_matched).toBe(2);
  });

  it('S3 delayed final (segment ended 9 s ago, inside window) still owns its segment', async () => {
    emitCompleted(1, 0.31, { startedAt: Date.now() - 11000, endedAt: Date.now() - 9000 });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().utterance_id).toBe(1);
    expect(lastPayload().energy).toBeCloseTo(0.31, 5);
  });

  it('S4 transcript without audio → text-only, explicit status + ids', async () => {
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    expect(lastPayload().correlation_status).toBe('text_only_no_audio');
    expect(lastPayload().transcript_event_id).toBe(1);
    const a = await audio();
    expect(a.corr_last_status).toBe('TEXT_ONLY_NO_AUDIO');
    expect(a.corr_text_only).toBe(1);
    expect(a.corr_matched).toBe(0);
  });

  it('S5 audio without transcript: implausible head segment is dropped, next final matches its own', async () => {
    // A's transcript never arrives; A was a 0.4 s blip. B's long final
    // cannot plausibly be A's words (rate), so A is dropped and B matches.
    emitCompleted(1, 0.31, { windowSeconds: 0.4, startedAt: Date.now() - 2600, endedAt: Date.now() - 2200 });
    emitCompleted(2, 0.55, { windowSeconds: 2 });
    TX('আজকে আমার মনটা সত্যিই খুব বেশি খারাপ লাগছে আজকে');
    await flush();
    expect(lastPayload().utterance_id).toBe(2);
    expect(lastPayload().energy).toBeCloseTo(0.55, 5);
    const a = await audio();
    expect(a.corr_matched).toBe(1);
    expect(a.corr_expired).toBeGreaterThanOrEqual(1);   // A dropped as implausible
  });

  it('S6 KEY: delayed final A during NEW live B attaches A (completed), never live B', async () => {
    emitCompleted(1, 0.31);
    emitLive(2, 0.55);
    TX('আজকে আমার মনটা ভালো নেই');   // A delayed final lands while B is live
    await flush();
    expect(lastPayload().utterance_id).toBe(1);
    expect(lastPayload().energy).toBeCloseTo(0.31, 5);   // A's audio, NOT B's 0.55
    emitCompleted(2, 0.55);
    TX('আজকে আমার খুব ভালো লাগছে');
    await flush();
    expect(lastPayload().utterance_id).toBe(2);
  });

  it('S7 FIFO: two completed queued, finals consume oldest first', async () => {
    emitCompleted(1, 0.31);
    emitCompleted(2, 0.55);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    TX('আজকে আমার খুব ভালো লাগছে');
    await flush();
    expect(voiceCalls()[0]!.payload.utterance_id).toBe(1);
    expect(voiceCalls()[1]!.payload.utterance_id).toBe(2);
  });

  it('S8 duplicate final (same text ≤2 s) → second is text-only, no double-consume', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(voiceCalls()).toHaveLength(2);
    expect(voiceCalls()[1]!.payload.energy).toBeUndefined();
    expect(voiceCalls()[1]!.payload.correlation_status).toBe('text_only_duplicate');
    const a = await audio();
    expect(a.corr_duplicate).toBe(1);
    expect(a.corr_matched).toBe(1);
  });

  it('S9 legitimate repeated sentence (>2 s apart) → two independent matches', async () => {
    let now = Date.now();
    const spy = vi.spyOn(Date, 'now').mockImplementation(() => now);
    try {
      emitCompleted(1, 0.31);
      TX('আজকে আমার মনটা ভালো নেই');
      await flush();
      now += 2600;
      emitCompleted(2, 0.44);
      TX('আজকে আমার মনটা ভালো নেই');
      await flush();
      expect(voiceCalls()).toHaveLength(2);
      expect(voiceCalls()[1]!.payload.utterance_id).toBe(2);
      const a = await audio();
      expect(a.corr_duplicate).toBe(0);
      expect(a.corr_matched).toBe(2);
    } finally { spy.mockRestore(); }
  });

  it('S10 silent segment (energy 0, peak 0) → dropped, text-only', async () => {
    emit('voice', {
      type: 'audioStats', inputLevel: 0, outputLevel: 0, micFrames: 500,
      lastMicFrameTs: Date.now(), voiceActive: false, rms: 0, peak: 0,
      turn: { frames: 40, activeFrames: 0, energy: 0, variation: 0, peak: 0, windowSeconds: 2 },
      utterance: { id: 1, state: 'idle', startedAt: Date.now() - 2000, frames: 40, activeFrames: 0, energy: 0, variation: 0, peak: 0, windowSeconds: 2 },
      completedUtterances: [{ id: 1, startedAt: Date.now() - 2000, endedAt: Date.now(), interrupted: false, frames: 40, activeFrames: 0, energy: 0, variation: 0, peak: 0, windowSeconds: 2 }],
      diagnostics: DIAG,
    });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    expect(lastPayload().correlation_status).toBe('text_only_ambiguous');
  });

  it('S11 invalid PCM record (0 frames) → dropped, text-only', async () => {
    emit('voice', {
      type: 'audioStats', inputLevel: 0.2, outputLevel: 0, micFrames: 500,
      lastMicFrameTs: Date.now(), voiceActive: true, rms: 0.01, peak: 0,
      turn: { frames: 0, activeFrames: 0, energy: 0.2, variation: 0, peak: 0, windowSeconds: 0 },
      utterance: { id: 1, state: 'idle', startedAt: Date.now(), frames: 0, activeFrames: 0, energy: 0.2, variation: 0, peak: 0, windowSeconds: 0 },
      completedUtterances: [{ id: 1, startedAt: Date.now(), endedAt: Date.now(), interrupted: false, frames: 0, activeFrames: 0, energy: 0.2, variation: 0, peak: 0, windowSeconds: 0 }],
      diagnostics: DIAG,
    });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
  });

  it('S12 session restart clears queue, counters and transcript ids', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    emit('voice', { type: 'state', state: 'connecting' });
    let a = await audio();
    expect(a.corr_matched).toBe(0);
    expect(a.corr_completed).toBe(0);
    expect(a.corr_pending).toBe(0);
    TX('আজকে আমার খুব ভালো লাগছে');
    await flush();
    a = await audio();
    expect(a.corr_text_only).toBe(1);
    expect(lastPayload().transcript_event_id).toBe(1);   // restarted sequence
    expect(lastPayload().energy).toBeUndefined();
  });

  it('S13 mute/live-only: live utterance is never eligible', async () => {
    emitLive(3, 0.4);
    emit('voice', { type: 'state', state: 'muted' });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    expect((await audio()).corr_last_status).toBe('TEXT_ONLY_NO_AUDIO');
  });

  it('S14 interrupted (barge-in cut) completed segment still matches its final', async () => {
    emitCompleted(4, 0.5, { interrupted: true });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().utterance_id).toBe(4);
    expect(lastPayload().energy).toBeCloseTo(0.5, 5);
  });

  it('S15 expired segment (ended 30 s ago) → text-only, counted expired', async () => {
    emitCompleted(40, 0.31, { startedAt: Date.now() - 32000, endedAt: Date.now() - 30000 });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    const a = await audio();
    expect(a.corr_expired).toBeGreaterThanOrEqual(1);
    expect(a.corr_matched).toBe(0);
  });

  it('S16 engine re-emission: consumed segment never resurrects for the next final', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().utterance_id).toBe(1);
    emitCompleted(1, 0.31);   // engine re-sends its whole completed queue
    TX('কালকে আবার কথা হবে ঠিক আছে');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    expect((await audio()).corr_matched).toBe(1);
  });

  it('S17 KNOWN LIMITATION pinned: out-of-order finals consume FIFO (inferred, not proven)', async () => {
    emitCompleted(1, 0.31);
    emitCompleted(2, 0.55);
    TX('আজকে আমার খুব ভালো লাগছে');   // B words first (violates stream order)
    await flush();
    // Mechanism behavior: FIFO attaches A. This is precisely why the status
    // is INFERRED_ORDER — with ID-less transcription this cannot be proven.
    expect(lastPayload().utterance_id).toBe(1);
    expect(lastPayload().correlation_status).toBe('matched_inferred_order');
  });

  it('S18 text-only fallback keeps Bangla/English/mixed wording intact', async () => {
    for (const text of [
      'আমার মনটা ভালো নেই।',
      'আজকে আমার খুব ভালো লাগছে।',
      "I'm feeling frustrated today.",
      'I am fine.',
      'আজকে I feel really tired.',
    ]) {
      TX(text);
      await flush();
      expect(lastPayload().text).toBe(text);
      expect(lastPayload().energy).toBeUndefined();
      expect(lastPayload().correlation_status).toBe('text_only_no_audio');
    }
    expect((await audio()).corr_text_only).toBeGreaterThanOrEqual(5);
  });

  it('S19 assistant playback never produces a user emotion payload', async () => {
    emitCompleted(5, 0.5);
    emit('voice', { type: 'transcript', role: 'assistant', text: 'অবশ্যই বাবু, শুনছি', final: true });
    await flush();
    expect(voiceCalls()).toHaveLength(0);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(voiceCalls()).toHaveLength(1);
    expect(lastPayload().utterance_id).toBe(5);
  });
});
