/**
 * v13.25.10 — transcript↔utterance correlation contract (spec §3).
 *
 * Gemini Live inputTranscription carries {text} ONLY — no utterance id, no
 * sequence, no ordering guarantee (verified contract). Without a proven
 * Transcript→Utterance identity, audio features are NEVER attached to a
 * transcript: uniqueness/freshness/rate-plausibility can reject candidates
 * but can never prove ownership. Every final therefore goes to text-only
 * emotion analysis (energy/variation/rate keys ABSENT — explicit
 * unavailable, never zero). Utterance records still feed System Status
 * diagnostics (completed/pending/expired counts). Scenarios map spec §11:
 * normal, consecutive, delayed, missing, out-of-order, duplicate event,
 * legitimate repeat, transcript-during-new-live-utterance, ambiguous,
 * session restart, mute, interrupted, playback contamination, expiry,
 * text-only wording.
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

describe('v13.25.10 correlation contract — audio is never attached', () => {
  it('S1 normal single utterance → text-only, features absent, counts recorded', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().text).toBe('আজকে আমার মনটা ভালো নেই');
    expect(lastPayload().energy).toBeUndefined();
    expect(lastPayload().variation).toBeUndefined();
    expect(lastPayload().rate).toBeUndefined();
    const a = await audio();
    expect(a.corr_last_status).toBe('TEXT_ONLY');
    expect(a.corr_text_only).toBe(1);
    expect(a.corr_completed).toBe(1);
    expect(a.corr_pending).toBe(1);   // record kept for diagnostics, never attached
    expect(a.corr_ambiguous).toBe(1); // a candidate existed — attach refused
  });

  it('S2 two consecutive utterances → both text-only, texts independent', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    emitCompleted(2, 0.55);
    TX('আজকে আমার খুব ভালো লাগছে');
    await flush();
    expect(voiceCalls()).toHaveLength(2);
    expect(voiceCalls()[0]!.payload.text).toBe('আজকে আমার মনটা ভালো নেই');
    expect(voiceCalls()[1]!.payload.text).toBe('আজকে আমার খুব ভালো লাগছে');
    expect(voiceCalls()[1]!.payload.energy).toBeUndefined();
    const a = await audio();
    expect(a.corr_text_only).toBe(2);
    expect(a.corr_completed).toBe(2);
  });

  it('S3 delayed transcript (utterance ended 9 s ago) → text-only', async () => {
    emitCompleted(1, 0.31, { startedAt: Date.now() - 11000, endedAt: Date.now() - 9000 });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    expect((await audio()).corr_last_status).toBe('TEXT_ONLY');
  });

  it('S4 missing transcript for A: B arrives → text-only, never A audio', async () => {
    emitCompleted(1, 0.31);                    // A's transcript never arrives
    emitCompleted(2, 0.55);
    TX('আজকে আমার খুব ভালো লাগছে');            // B's transcript
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    const a = await audio();
    expect(a.corr_ambiguous).toBeGreaterThanOrEqual(1);
    expect(a.corr_text_only).toBe(1);
  });

  it('S5 out-of-order transcripts → both text-only', async () => {
    emitCompleted(1, 0.31);
    emitCompleted(2, 0.55);
    TX('আজকে আমার খুব ভালো লাগছে');            // B first
    await flush();
    TX('আজকে আমার মনটা ভালো নেই');             // A second
    await flush();
    expect(voiceCalls()).toHaveLength(2);
    expect(voiceCalls()[0]!.payload.energy).toBeUndefined();
    expect(voiceCalls()[1]!.payload.energy).toBeUndefined();
    expect((await audio()).corr_text_only).toBe(2);
  });

  it('S6 duplicate final event → counted, both text-only', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(voiceCalls()).toHaveLength(2);
    expect(voiceCalls()[1]!.payload.energy).toBeUndefined();
    const a = await audio();
    expect(a.corr_duplicate).toBe(1);
    expect(a.corr_text_only).toBe(2);
  });

  it('S7 legitimate repeated sentence (>2 s apart, two utterances) → two independent text analyses', async () => {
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
      expect(voiceCalls()[1]!.payload.text).toBe('আজকে আমার মনটা ভালো নেই');
      expect(voiceCalls()[1]!.payload.energy).toBeUndefined();
      const a = await audio();
      expect(a.corr_duplicate).toBe(0);
      expect(a.corr_text_only).toBe(2);
    } finally {
      spy.mockRestore();
    }
  });

  it('S8 KEY: delayed transcript A arriving DURING new live utterance B → B audio never attaches', async () => {
    emitCompleted(1, 0.31);                    // A done, its transcript delayed…
    emitLive(2, 0.55);                         // …while the user speaks B now
    TX('আজকে আমার মনটা ভালো নেই');             // A's delayed final lands during B
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    const a = await audio();
    expect(a.corr_last_status).toBe('TEXT_ONLY');
    expect(a.corr_ambiguous).toBeGreaterThanOrEqual(1);
  });

  it('S9 ambiguous: two completed candidates → text-only', async () => {
    emitCompleted(1, 0.31);
    emitCompleted(2, 0.55);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    expect((await audio()).corr_text_only).toBe(1);
  });

  it('S10 session restart clears records and counters', async () => {
    emitCompleted(1, 0.31);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    emit('voice', { type: 'state', state: 'connecting' });   // NEW session
    let a = await audio();
    expect(a.corr_text_only).toBe(0);
    expect(a.corr_completed).toBe(0);
    expect(a.corr_pending).toBe(0);
    TX('আজকে আমার খুব ভালো লাগছে');
    await flush();
    a = await audio();
    expect(a.corr_text_only).toBe(1);
    expect(lastPayload().energy).toBeUndefined();
  });

  it('S11 mute during speech: transcript after mute stays text-only', async () => {
    emitLive(3, 0.4);
    emit('voice', { type: 'state', state: 'muted' });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    expect((await audio()).corr_last_status).toBe('TEXT_ONLY');
  });

  it('S12 interrupted (barge-in cut) utterance → still text-only', async () => {
    emitCompleted(4, 0.5, { interrupted: true });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
  });

  it('S13 assistant playback never produces a user emotion payload', async () => {
    emitCompleted(5, 0.5);
    emit('voice', { type: 'transcript', role: 'assistant', text: 'অবশ্যই বাবু, শুনছি', final: true });
    await flush();
    expect(voiceCalls()).toHaveLength(0);
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(voiceCalls()).toHaveLength(1);
    expect(lastPayload().energy).toBeUndefined();
  });

  it('S14 expired candidate cleanup: bounded log, expired counted, never attached', async () => {
    emitCompleted(40, 0.31, { startedAt: Date.now() - 32000, endedAt: Date.now() - 30000 });
    TX('আজকে আমার মনটা ভালো নেই');
    await flush();
    expect(lastPayload().energy).toBeUndefined();
    const a = await audio();
    expect(a.corr_expired).toBeGreaterThanOrEqual(1);
    expect(a.corr_pending).toBe(0);
  });

  it('S15 text-only fallback keeps Bangla/English/mixed wording intact, no fabricated audio', async () => {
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
    expect(a.corr_text_only).toBeGreaterThanOrEqual(5);
    expect(a.corr_last_status).toBe('TEXT_ONLY');
  });
});
