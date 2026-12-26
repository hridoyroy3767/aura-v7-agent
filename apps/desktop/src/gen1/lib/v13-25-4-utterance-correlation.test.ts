/**
 * v13.25.4 — transcript↔utterance correlation reliability.
 *
 * v13.25.3 attached the OLDEST unconsumed completed utterance to the next
 * final transcript. That misfires when a transcript is missing/delayed or
 * arrives out of order: utterance A's audio can land on transcript B.
 * Gemini's inputTranscription carries no utterance id ({text} only —
 * verified contract), so exact-id matching is impossible without inventing
 * fields. The v13.25.4 contract instead attaches audio ONLY on a
 * uniqueness proof:
 *   - exactly one candidate (or a lone live utterance)  → MATCHED
 *   - live utterance + any completed candidate          → AMBIGUOUS ({} )
 *   - ≥2 completed candidates                           → AMBIGUOUS ({})
 *   - same final text redelivered, no new utterance     → DUPLICATE ({})
 *   - no candidate / expired                           → TEXT_ONLY ({})
 * Non-matches still post text-only analysis (energy key ABSENT — never 0,
 * never stale). Counters surface in /v1/status audio diagnostics.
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

describe('v13.25.4 correlation contract', () => {
  it('T1 normal: one utterance + one transcript → matched with its own features', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.31, 5);
    const a = await audio();
    expect(a.corr_last_status).toBe('MATCHED');
    expect(a.corr_matched).toBe(1);
    expect(a.corr_pending).toBe(0);
    expect(a.corr_completed).toBe(1);
  });

  it('T2 two consecutive utterances in order → each transcript gets its own audio', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.31, 5);
    emitCompleted(2, 0.55);
    TX('আজকে আমার খুব ভালো লাগছে');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.55, 5);   // B's audio, not A's
    const a = await audio();
    expect(a.corr_matched).toBe(2);
    expect(a.corr_ambiguous).toBe(0);
  });

  it('T3 (v13.25.9) delayed transcript: within the freshness window still matches', async () => {
    emitCompleted(1, 0.31, { startedAt: Date.now() - 4500, endedAt: Date.now() - 2500 });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.31, 5);
    expect((await audio()).corr_last_status).toBe('MATCHED');
  });

  it('T15 (v13.25.9) stale sole candidate: ended 9 s ago, transcript arrives → STALE text-only, never attached', async () => {
    // User P1 scenario: A's transcript was lost; B (never segmented locally)
    // spoke; B's transcript arrives with A as the ONLY pending candidate.
    // Uniqueness alone must NOT attach A's audio to B's words.
    emitCompleted(1, 0.31, { startedAt: Date.now() - 11000, endedAt: Date.now() - 9000 });
    TX('আজকে আমার খুব ভালো লাগছে');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    const a = await audio();
    expect(a.corr_last_status).toBe('STALE');
    expect(a.corr_stale).toBe(1);
    expect(a.corr_matched).toBe(0);
  });

  it('T16 (v13.25.9) rate sanity: 2-word transcript cannot own a 20 s utterance', async () => {
    emitCompleted(1, 0.31, { startedAt: Date.now() - 20000, endedAt: Date.now() - 100 });
    TX('ভালো আছি');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    const a = await audio();
    expect(a.corr_last_status).toBe('AMBIGUOUS');   // implausible attach refused
    expect(a.corr_matched).toBe(0);
  });

  it('T17 (v13.25.9) rate sanity: 15-word transcript cannot own a 0.4 s blip', async () => {
    emitCompleted(1, 0.31, { startedAt: Date.now() - 500, endedAt: Date.now() - 100 });
    TX('আজকে আমার মনটা অনেক বেশি খারাপ লাগছে তুমি কি আমাকে একটু সাহায্য করতে পারবে এখনই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    expect((await audio()).corr_matched).toBe(0);
  });

  it('T18 (v13.25.9) live match also passes rate sanity (normal speech unaffected)', async () => {
    emitLive(7, 0.42);
    TX('আজকে আমার মনটা ভালো নেই');   // 5 words over ~1.8 s live ≈ 2.8 w/s — plausible
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.42, 5);
    expect((await audio()).corr_last_status).toBe('MATCHED');
  });

  it('T4a missing transcript: pending A makes B ambiguous — A never contaminates B', async () => {
    emitCompleted(1, 0.31);                    // A's transcript never arrives
    emitCompleted(2, 0.55);
    TX('আজকে আমার খুব ভালো লাগছে');            // B's transcript
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    const a = await audio();
    expect(a.corr_last_status).toBe('AMBIGUOUS');
    expect(a.corr_matched).toBe(0);
  });

  it('T4b expired A is purged; fresh B alone matches with B features', async () => {
    emitCompleted(1, 0.31, { endedAt: Date.now() - 25_000 });   // long expired
    emitCompleted(2, 0.44);
    TX('আজকে আমার খুব ভালো লাগছে');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.44, 5);
    const a = await audio();
    expect(a.corr_expired).toBeGreaterThanOrEqual(1);
    expect(a.corr_completed).toBe(2);
  });

  it('T5 out-of-order transcripts: safe rejection, never cross-attached', async () => {
    emitCompleted(1, 0.31);
    emitCompleted(2, 0.55);
    TX('আজকে আমার খুব ভালো লাগছে');            // B's words arrive first
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    TX('আজকে আমার মনটা ভালো নেই');              // then A's words
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    const a = await audio();
    expect(a.corr_matched).toBe(0);
    expect(a.corr_ambiguous).toBe(2);
  });

  it('T6 duplicate final transcript cannot consume a second utterance', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.31, 5);
    emitCompleted(2, 0.55);                    // B completes right after
    TX('আজকে আমার মনটা ভালো নেই');             // A's final redelivered
    await flush();
    expect(lastPayload().energy).toBeUndefined();   // B's audio NOT stolen
    let a = await audio();
    expect(a.corr_duplicate).toBe(1);
    expect(a.corr_matched).toBe(1);
    // B remains available for its OWN transcript:
    TX('আজকে আমার খুব ভালো লাগছে ঠিক এখন');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.55, 5);
    a = await audio();
    expect(a.corr_matched).toBe(2);
  });

  it('T6b immediate redelivery (no new utterance) → DUPLICATE status, no audio', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.31, 5);
    TX('আজকে আমার মনটা ভালো নেই');             // same frame again, nothing new spoken
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    const a = await audio();
    expect(a.corr_last_status).toBe('DUPLICATE');
    expect(a.corr_duplicate).toBe(1);
    expect(a.corr_matched).toBe(1);
  });

  it('T7 legitimate repeated speech: same sentence twice, two utterances, both matched', async () => {
    // Real repetition takes real time (speaking again + endpointing):
    // advance the clock 2.6 s between the two deliveries.
    let fakeNow = Date.now();
    vi.spyOn(Date, 'now').mockImplementation(() => fakeNow);
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.31, 5);
    fakeNow += 2600;
    emitCompleted(2, 0.48);                    // user actually says it again
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.48, 5);
    const a = await audio();
    expect(a.corr_matched).toBe(2);
    expect(a.corr_duplicate).toBe(0);
  });

  it('T8 ambiguous: two candidates, one transcript → text-only, nothing attached', async () => {
    emitCompleted(1, 0.31);
    emitCompleted(2, 0.55);
    TX('কিছু একটা বলেছিলাম ঠিক মনে নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    expect(lastPayload().variation).toBeUndefined();
    expect(lastPayload().rate).toBeUndefined();
    expect((await audio()).corr_last_status).toBe('AMBIGUOUS');
  });

  it('T9 assistant playback level never becomes a user feature', async () => {
    emit('voice', {
      type: 'audioStats', inputLevel: 0, outputLevel: 0.9, micFrames: 800,
      lastMicFrameTs: Date.now(), voiceActive: false, rms: 0, peak: 0,
      turn: { frames: 0, activeFrames: 0, energy: 0, variation: 0, peak: 0, windowSeconds: 0 },
      utterance: { id: 0, state: 'idle', startedAt: 0, frames: 0, activeFrames: 0, energy: 0, variation: 0, peak: 0, windowSeconds: 0 },
      completedUtterances: [],
      diagnostics: { ...DIAG, playing: true },
    });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    expect((await audio()).corr_last_status).toBe('TEXT_ONLY');
  });

  it('T10 transcript during natural-pause hangover matches the live utterance', async () => {
    emitLive(3, 0.26, 'hangover');
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.26, 5);
    expect((await audio()).corr_last_status).toBe('MATCHED');
  });

  it('T11 interrupted (barge-in cut) completed utterance still correlates honestly', async () => {
    emitCompleted(4, 0.38, { interrupted: true });
    TX('থামো একটু শোনো আমার কথা');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.38, 5);
  });

  it('T12 session restart clears pending records and counters (ids may restart)', async () => {
    emitCompleted(1, 0.31);                    // pending, never correlated
    TX('আজকে আমার খুব ভালো লাগছে');
    await flush();                              // matches (single candidate)
    emit('voice', { type: 'state', state: 'connecting' });   // NEW session
    let a = await audio();
    expect(a.corr_pending).toBe(0);
    expect(a.corr_matched).toBe(0);
    expect(a.corr_completed).toBe(0);
    emitCompleted(1, 0.49);                    // new session's utterance id 1
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeCloseTo(0.49, 5);       // new session's audio, no leak
  });

  it('T13 expiry/cleanup: log stays bounded, expired records counted and dropped', async () => {
    for (let i = 0; i < 12; i += 1) emitCompleted(20 + i, 0.3);
    let a = await audio();
    expect(a.corr_pending).toBeLessThanOrEqual(8);       // bounded log
    // aged record expires at correlation time and can never match:
    emitCompleted(40, 0.31, { endedAt: Date.now() - 30_000 });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    a = await audio();
    expect(a.corr_expired).toBeGreaterThanOrEqual(1);
  });

  it('T14 text-only fallback keeps Bangla/English/mixed wording intact, no fabricated audio', async () => {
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
    }
    const a = await audio();
    expect(a.corr_matched).toBe(0);
    expect(a.corr_text_only).toBeGreaterThanOrEqual(5);
  });
});
