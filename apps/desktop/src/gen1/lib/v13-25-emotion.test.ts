/**
 * v13.25 — Emotion & Empathy shell surface:
 *  - the mic-level rolling buffer yields coarse arousal features (or null
 *    when there is not enough signal yet);
 *  - the local toggle mirror defaults ON and gates the voice hook;
 *  - the final USER transcript posts emotion_voice with those features —
 *    partials and assistant words never do;
 *  - prefs/state routes ride MemoryManage (no new IPC op), and
 *    emotionPromptForVoice joins delivery + hint best-effort.
 * Chain: shim → bridge backend → fake MemoryManage transport.
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { installGen1Bridge } from './shim';
import {
  LevelBuffer, emotionFlagOn, setEmotionFlagLocal, voiceLevels,
} from './emotionVoice';
import { emotionPromptForVoice, setTransport } from '../../bridge/backend';
import { emit } from '../../bridge/events';
import type { Transport } from '../../lib/ipc';

const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];
let enabled = true;
let lastVoiceState: Record<string, unknown> | null = null;

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'MemoryManage') {
      const action = String(payload.action ?? '');
      if (action === 'emotion_prefs') {
        if (typeof payload.automatic === 'boolean') enabled = payload.automatic;
        return { v: 7, id: 'e', op, ok: true, result: { prefs: { enabled } } } as never;
      }
      if (action === 'emotion_state') {
        return { v: 7, id: 'e', op, ok: true, result: { state: lastVoiceState } } as never;
      }
      if (action === 'emotion_voice') {
        lastVoiceState = {
          primary: 'sad', confidence: 1.0, strategy: 'comfort',
          hint: 'HINT-TEXT', delivery: 'DELIVERY-TEXT', source: 'voice',
          updated_at: 1798000000,
        };
        return { v: 7, id: 'e', op, ok: true, result: { state: lastVoiceState } } as never;
      }
    }
    return { v: 7, id: 'x', op, ok: true, result: { ok: true, configured: false, data: {} } } as never;
  },
};

function bridge() {
  return (window as unknown as { aura: { api(m: string, p: string, b?: unknown): Promise<{ status: number; data: any }> } }).aura;
}
const memCalls = (action: string) => calls.filter((c) => c.op === 'MemoryManage' && c.payload.action === action);
/** the shim's bridgeCall is fire-and-forget async — let it land first */
const flush = () => new Promise((r) => setTimeout(r, 20));

beforeAll(() => {
  setTransport(stub);
  installGen1Bridge();
});

beforeEach(() => {
  calls.length = 0;
  enabled = true;
  lastVoiceState = null;
  window.localStorage.clear();
  voiceLevels.clear();
});

// ── LevelBuffer ────────────────────────────────────────────────────────────

describe('LevelBuffer', () => {
  it('returns null until MIN_SAMPLES frames land in the window', () => {
    const b = new LevelBuffer();
    b.push(0.5, 1000);
    b.push(0.6, 1100);
    expect(b.features(1200)).toBeNull();
  });

  it('computes energy mean, variation and rate over the last 6s', () => {
    const b = new LevelBuffer();
    // steady loud-ish frames every 100ms for 1s → rate ≈ 10/s
    for (let i = 0; i < 10; i += 1) b.push(0.8, 1000 + i * 100);
    const f = b.features(1900);
    expect(f).not.toBeNull();
    expect(f!.energy).toBeCloseTo(0.8, 5);
    expect(f!.variation).toBeCloseTo(0, 5);
    expect(f!.rate).toBeGreaterThan(8);
    expect(f!.rate).toBeLessThan(13);
  });

  it('variation grows with level swings; stale samples fall out of the window', () => {
    const b = new LevelBuffer();
    for (let i = 0; i < 6; i += 1) b.push(i % 2 === 0 ? 0.1 : 0.9, 1000 + i * 100);
    const f = b.features(1500);
    expect(f!.variation).toBeGreaterThan(0.3);
    // 10s later every sample is outside the 6s window → null again
    expect(b.features(11500)).toBeNull();
  });

  it('clamps levels to [0,1] and ignores non-finite input', () => {
    const b = new LevelBuffer();
    b.push(5, 1000);
    b.push(Number.NaN, 1100);
    b.push(-2, 1200);
    expect(b.size).toBe(2);
    b.clear();
    expect(b.size).toBe(0);
    expect(b.features(1200)).toBeNull();
  });
});

// ── toggle flag mirror ─────────────────────────────────────────────────────

describe('emotion flag mirror', () => {
  it('defaults ON and round-trips the local mirror', () => {
    expect(emotionFlagOn()).toBe(true);
    setEmotionFlagLocal(false);
    expect(emotionFlagOn()).toBe(false);
    setEmotionFlagLocal(true);
    expect(emotionFlagOn()).toBe(true);
  });
});

// ── shim voice hook ────────────────────────────────────────────────────────

describe('voice hook', () => {
  it('final USER words post emotion_voice with correlated utterance features; partials/assistant never do', async () => {
    // v13.25.3: features come from the COMPLETED utterance (engine-endpointed,
    // correlated by id) — loose level frames no longer qualify as evidence.
    emit('voice', {
      type: 'audioStats', inputLevel: 0.6, outputLevel: 0.05, micFrames: 900,
      lastMicFrameTs: Date.now(), voiceActive: true, rms: 0.15, peak: 0.7,
      turn: { frames: 40, activeFrames: 36, energy: 0.62, variation: 0.18, peak: 0.7, windowSeconds: 3 },
      utterance: { id: 5, state: 'idle', startedAt: Date.now() - 3000, frames: 40, activeFrames: 36, energy: 0.62, variation: 0.18, peak: 0.7, windowSeconds: 3 },
      completedUtterances: [{ id: 5, startedAt: Date.now() - 3000, endedAt: Date.now(), interrupted: false, frames: 40, activeFrames: 36, energy: 0.62, variation: 0.18, peak: 0.7, windowSeconds: 3 }],
      diagnostics: { permission: 'granted' },
    });
    emit('voice', { type: 'transcript', role: 'user', text: 'মনটা ভালো নেই, একটু শুনবে', final: false });
    emit('voice', { type: 'transcript', role: 'assistant', text: 'অবশ্যই বাবু', final: true });
    expect(memCalls('emotion_voice')).toHaveLength(0);

    emit('voice', { type: 'transcript', role: 'user', text: 'আজকে আমার মনটা ভালো নেই', final: true });
    await flush();
    expect(memCalls('emotion_voice')).toHaveLength(1);
    const payload = memCalls('emotion_voice')[0]!.payload;
    expect(payload.text).toContain('মনটা ভালো নেই');
    expect(payload.energy).toBeCloseTo(0.62, 5);
    expect(payload.variation).toBeCloseTo(0.18, 5);
    expect(typeof payload.rate).toBe('number');
  });

  it('posts nothing when the local toggle mirror is OFF', async () => {
    setEmotionFlagLocal(false);
    for (let i = 0; i < 8; i += 1) emit('voice', { type: 'level', in: 0.7, out: 0.05 });
    emit('voice', { type: 'transcript', role: 'user', text: 'আজকে আমার মনটা ভালো নেই', final: true });
    await flush();
    expect(memCalls('emotion_voice')).toHaveLength(0);
  });

  it('still posts the words (text-only analysis) when no level frames arrived', async () => {
    emit('voice', { type: 'transcript', role: 'user', text: 'আমি খুব দুশ্চিন্তায় আছি', final: true });
    await flush();
    expect(memCalls('emotion_voice')).toHaveLength(1);
    const payload = memCalls('emotion_voice')[0]!.payload;
    expect(payload.energy).toBeUndefined();
  });
});

// ── backend routes + voice steering read ───────────────────────────────────

describe('emotion routes', () => {
  it('prefs route mirrors enabled through MemoryManage emotion_prefs', async () => {
    const r = await bridge().api('POST', '/records/emotion/prefs', { enabled: false });
    expect(r.status).toBe(200);
    expect(enabled).toBe(false);
    expect(memCalls('emotion_prefs')[0]!.payload.automatic).toBe(false);
  });

  it('voice route validates text and returns the runtime state', async () => {
    const bad = await bridge().api('POST', '/records/emotion/voice', { text: '  ' });
    expect(bad.status).toBe(422);
    const ok = await bridge().api('POST', '/records/emotion/voice', {
      text: 'আজকে আমার মনটা ভালো নেই', energy: 0.1, variation: 0.02, rate: 5,
    });
    expect(ok.status).toBe(200);
    expect(ok.data.state.primary).toBe('sad');
    expect(memCalls('emotion_voice')).toHaveLength(1);
  });

  it('state route reads the voice session state', async () => {
    lastVoiceState = { primary: 'calm', confidence: 0.8, hint: '', delivery: 'D', source: 'voice', updated_at: 1 };
    const r = await bridge().api('POST', '/records/emotion/state', { query: 'voice' });
    expect(r.data.state.primary).toBe('calm');
  });

  it('emotionPromptForVoice joins delivery + hint, and is empty when no state', async () => {
    expect(await emotionPromptForVoice()).toBe('');
    lastVoiceState = { primary: 'sad', confidence: 1, hint: 'HINT-TEXT', delivery: 'DELIVERY-TEXT', source: 'voice', updated_at: 1 };
    expect(await emotionPromptForVoice()).toBe('DELIVERY-TEXT\n\nHINT-TEXT');
  });
});
