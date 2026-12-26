/**
 * v13.25.2 — real measurement reaches System Status + the Emotion System.
 * Before this round, shim counters counted fabricated level events and the
 * emotion hook sent frame-rate as "rate". Now:
 *  - audioStats frames (engine-measured) are authoritative for snap():
 *    frames_received = processed mic frames, output_level measured or null,
 *    diagnostics (permission/devices/context/socket/fallback) exposed;
 *  - the final-transcript emotion POST carries the engine's per-turn
 *    aggregates (energy/variation) + rate as transcript CHARS/sec;
 *  - the analysis result is emitted back as emotionHint (per-turn guidance);
 *  - toggle OFF posts nothing and clears guidance;
 *  - enumeration probes when EITHER kind is unnamed (was: both).
 * Chain: shim → bridge backend → fake transport. Level/stats frames are
 * injected through the real bridge 'voice' channel.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { installGen1Bridge } from './shim';
import { setEmotionFlagLocal } from './emotionVoice';
import { setTransport } from '../../bridge/backend';
import { emit, subscribe } from '../../bridge/events';
import type { Transport } from '../../lib/ipc';

const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];
const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'MemoryManage' && payload.action === 'emotion_voice') {
      return {
        v: 7, id: 'e', op, ok: true,
        result: {
          state: {
            primary: 'sad', confidence: 1.0, strategy: 'comfort',
            hint: 'HINT-TEXT', delivery: 'DELIV-TEXT', source: 'voice',
            updated_at: 1798000000, uncertain: false,
            features_available: { energy: true, variation: true, rate: true, pitch: false, prosody: false },
          },
        },
      } as never;
    }
    return { v: 7, id: 'x', op, ok: true, result: { ok: true, configured: false, data: {} } } as never;
  },
};

function bridge() {
  return (window as unknown as { aura: { api(m: string, p: string, b?: unknown): Promise<{ status: number; data: any }> } }).aura;
}
const emotionVoiceCalls = () => calls.filter((c) => c.op === 'MemoryManage' && c.payload.action === 'emotion_voice');
const flush = () => new Promise((r) => setTimeout(r, 25));

const hintFrames: Array<Record<string, any>> = [];

function emitTurnStats(turn: Record<string, unknown>) {
  emit('voice', {
    type: 'audioStats',
    inputLevel: 0.3, outputLevel: 0.1, micFrames: 321, lastMicFrameTs: Date.now(),
    voiceActive: true, rms: 0.07, peak: 0.4, turn,
    diagnostics: { permission: 'granted', audioContextState: 'running', socketState: 1, inputDeviceId: 'mic-1', outputDeviceId: 'spk-1', inputFellBack: false, outputFellBack: false, outputUnsupported: false, playing: false },
  });
}

beforeAll(() => {
  setTransport(stub);
  installGen1Bridge();
  subscribe('voice', (frame) => {
    try {
      const data = JSON.parse(frame.data) as Record<string, any>;
      if (data.type === 'emotionHint') hintFrames.push(data);
    } catch { /* ignore */ }
  });
});

beforeEach(() => {
  calls.length = 0;
  hintFrames.length = 0;
  window.localStorage.clear();
  emit('voice', { type: 'state', state: 'connecting' }); // resets counters/stats
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('status counters from measured stats', () => {
  it('audioStats are authoritative: engine frame count, levels, diagnostics', async () => {
    emit('voice', {
      type: 'audioStats',
      inputLevel: 0.33, outputLevel: 0.22, micFrames: 1234, lastMicFrameTs: Date.now(),
      voiceActive: true, rms: 0.08, peak: 0.5,
      turn: { frames: 40, activeFrames: 30, energy: 0.3, variation: 0.1, peak: 0.5, windowSeconds: 2 },
      diagnostics: {
        permission: 'granted', audioContextState: 'running', socketState: 1,
        inputDeviceId: 'mic-long-id-123456789', outputDeviceId: 'spk-9',
        inputFellBack: false, outputFellBack: true, outputUnsupported: true, playing: true,
      },
    });
    const r = await bridge().api('GET', '/v1/status');
    expect(r.data.audio.frames_received).toBe(1234);
    expect(r.data.audio.input_level).toBeCloseTo(0.33, 5);
    expect(r.data.audio.output_level).toBeCloseTo(0.22, 5);
    expect(r.data.audio.last_frame_age_s).toBeLessThan(5);
    expect(r.data.audio.mic_permission).toBe('granted');
    expect(r.data.audio.selected_mic).toBe('mic-long-id-'); // truncated, no secrets
    expect(r.data.audio.selected_speaker).toBe('spk-9');
    expect(r.data.audio.audio_context_state).toBe('running');
    expect(r.data.audio.socket_state).toBe(1);
    expect(r.data.audio.output_fallback).toBe(true);
    expect(r.data.audio.output_unsupported).toBe(true);
    expect(r.data.audio.playing).toBe(true);
  });

  it('without measured stats, output_level is honestly null (never fabricated)', async () => {
    const r = await bridge().api('GET', '/v1/status');
    expect(r.data.audio.output_level).toBeNull();
    expect(r.data.audio.frames_received).toBe(0);
  });
});

describe('emotion features from real turn aggregates', () => {
  it('final transcript posts engine energy/variation + chars/sec rate', async () => {
    emitTurnStats({ frames: 50, activeFrames: 45, energy: 0.31, variation: 0.12, peak: 0.8, windowSeconds: 2 });
    const text = 'আজকে আমার মনটা ভালো নেই, একটু শুনবে';
    emit('voice', { type: 'transcript', role: 'user', text, final: true });
    await flush();
    expect(emotionVoiceCalls()).toHaveLength(1);
    const payload = emotionVoiceCalls()[0]!.payload;
    expect(payload.text).toBe(text); // wording preserved verbatim (Bangla)
    expect(payload.energy).toBeCloseTo(0.31, 5);
    expect(payload.variation).toBeCloseTo(0.12, 5);
    expect(payload.rate).toBeCloseTo(Math.round((text.length / 2) * 1000) / 1000, 5);
  });

  it('mixed Bangla-English wording reaches analysis unchanged', async () => {
    emitTurnStats({ frames: 30, activeFrames: 25, energy: 0.2, variation: 0.05, peak: 0.4, windowSeconds: 1.5 });
    const text = 'Aura, Chrome open করো।';
    emit('voice', { type: 'transcript', role: 'user', text, final: true });
    await flush();
    expect(emotionVoiceCalls()[0]!.payload.text).toBe(text);
  });

  it('analysis result comes back as a per-turn emotionHint frame', async () => {
    emitTurnStats({ frames: 10, activeFrames: 8, energy: 0.2, variation: 0.05, peak: 0.4, windowSeconds: 1 });
    emit('voice', { type: 'transcript', role: 'user', text: 'আজকে আমার মনটা ভালো নেই', final: true });
    await vi.waitFor(() => expect(hintFrames.length).toBeGreaterThan(0));
    expect(hintFrames[hintFrames.length - 1]!.text).toBe('DELIV-TEXT\n\nHINT-TEXT');
  });

  it('toggle OFF: nothing posted, guidance cleared', async () => {
    setEmotionFlagLocal(false);
    emit('voice', { type: 'transcript', role: 'user', text: 'আজকে আমার মনটা ভালো নেই', final: true });
    await flush();
    expect(emotionVoiceCalls()).toHaveLength(0);
    expect(hintFrames[hintFrames.length - 1]?.text).toBe('');
  });
});

describe('device enumeration probe (either kind unnamed)', () => {
  const dev = (kind: string, deviceId: string, label = '') => ({ kind, deviceId, label, groupId: '' });

  it('probes when only the SPEAKER list is unnamed (mic already readable)', async () => {
    let round = 0;
    const enumerateDevices = vi.fn(async () => (round++ === 0
      ? [dev('audioinput', 'mic-1', 'USB Mic'), dev('audiooutput', '')]
      : [dev('audioinput', 'mic-1', 'USB Mic'), dev('audiooutput', 'spk-1')]));
    const getUserMedia = vi.fn(async () => ({ getTracks: () => [{ stop: vi.fn() }] }));
    vi.stubGlobal('navigator', {
      mediaDevices: { enumerateDevices, getUserMedia },
      hardwareConcurrency: 8, platform: 'Win32',
    });
    const r = await bridge().api('GET', '/v1/audio/devices');
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    expect(r.data.inputs).toEqual([{ id: 'mic-1', name: 'USB Mic' }]);
    expect(r.data.outputs).toEqual([{ id: 'spk-1', name: 'Speaker' }]);
  });
});
