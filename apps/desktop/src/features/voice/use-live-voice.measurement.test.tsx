/**
 * v13.25.2 — REAL microphone measurement (P0). Before this round the level
 * stream was fixed event flags (0.15/0.4/0.5); nothing measured the PCM that
 * is streamed to Gemini. These tests drive SYNTHETIC PCM through the real
 * onaudioprocess path and assert on the measured events — different sample
 * amplitudes must produce different measured levels, silence must read ~0,
 * and a muted mic must never read as speech.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { measureFrame, normalizeLevel, useLiveVoice, type LiveEvent } from './use-live-voice';

class FakeWebSocket {
  static latest: FakeWebSocket | null = null;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  readyState = 0;
  send = vi.fn();
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  closed = false;
  constructor(readonly url: string) { FakeWebSocket.latest = this; }
  close() { this.closed = true; this.readyState = 3; }
  open() { this.readyState = FakeWebSocket.OPEN; this.onopen?.(new Event('open')); }
  serverSend(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) } as MessageEvent);
  }
  sentJson(): Array<Record<string, any>> {
    return this.send.mock.calls.map((c) => JSON.parse(String(c[0])));
  }
}

interface FakeProcessor {
  connect: ReturnType<typeof vi.fn>;
  disconnect: ReturnType<typeof vi.fn>;
  onaudioprocess: ((e: { inputBuffer: { getChannelData: () => Float32Array } }) => void) | null;
}
let lastProcessor: FakeProcessor | null = null;
const trackStops: Array<ReturnType<typeof vi.fn>> = [];

class FakeAudioContext {
  state = 'running';
  sampleRate = 48_000;
  currentTime = 0;
  destination = {};
  resume = vi.fn(async () => {});
  close = vi.fn(async () => {});
  // NOTE: no setSinkId unless a test adds one — the unsupported path is real.
  createBuffer(_ch: number, count: number, rate: number) {
    return { duration: count / rate, getChannelData: () => new Float32Array(count) };
  }
  createBufferSource() {
    return { connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn(), buffer: null, onended: null };
  }
  createMediaStreamSource() { return { connect: vi.fn(), disconnect: vi.fn() }; }
  createScriptProcessor(): FakeProcessor {
    lastProcessor = { connect: vi.fn(), disconnect: vi.fn(), onaudioprocess: null };
    return lastProcessor;
  }
  createGain() { return { gain: { value: 0 }, connect: vi.fn(), disconnect: vi.fn() }; }
}

type Observed = LiveEvent & Record<string, any>;
let observed: Observed[] = [];
let deviceChangeHandler: (() => void) | null = null;

interface HarnessOpts { supportsContextUpdate?: boolean; outputDeviceId?: string | null }
function VoiceHarness(opts: HarnessOpts) {
  const voice = useLiveVoice({ onEvent: (event) => { observed.push(event as Observed); } });
  return <>
    <button onClick={() => voice.start({
      url: 'wss://generativelanguage.googleapis.com/ws/live?access_token=tok',
      direct: true,
      setup: { model: 'models/gemini-3.8-live' },
      outputDeviceId: opts.outputDeviceId ?? null,
      supportsContextUpdate: opts.supportsContextUpdate === true,
    })}>Connect</button>
    <button onClick={() => voice.setMuted(true)}>Mute</button>
    <button onClick={() => voice.setMuted(false)}>Unmute</button>
    <button onClick={() => voice.interrupt()}>Interrupt</button>
    <button onClick={() => voice.stop()}>Stop</button>
    <button onClick={() => { voice.updateEmotionInstruction('GUIDANCE-TEXT'); }}>Push guidance</button>
    <span role="status">{voice.status}</span>
  </>;
}

const constSamples = (v: number, n = 4096) => new Float32Array(n).fill(v);

let fakeNow = 1_700_000_000_000;
function driveMic(samples: Float32Array) {
  // advance the clock past the 100 ms measurement throttle so every driven
  // frame produces its measured event (real callbacks arrive ~85 ms apart)
  fakeNow += 120;
  act(() => {
    lastProcessor?.onaudioprocess?.({ inputBuffer: { getChannelData: () => samples } });
  });
}
const measuredEvents = () => observed.filter((e) => e.type === 'app.audio.measured');
const lastMeasured = () => measuredEvents()[measuredEvents().length - 1];

async function connect(opts: HarnessOpts = {}) {
  const stream = {
    getTracks: () => trackStops.map((stop) => ({ stop })),
    getAudioTracks: () => trackStops.map((stop) => ({ stop })),
  };
  vi.stubGlobal('WebSocket', FakeWebSocket);
  vi.stubGlobal('navigator', {
    mediaDevices: {
      getUserMedia: vi.fn(async () => stream),
      addEventListener: vi.fn((_n: string, cb: () => void) => { deviceChangeHandler = cb; }),
      removeEventListener: vi.fn(),
    },
  });
  vi.stubGlobal('AudioContext', FakeAudioContext);
  const view = render(<VoiceHarness {...opts} />);
  fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
  await waitFor(() => expect(FakeWebSocket.latest).not.toBeNull());
  const socket = FakeWebSocket.latest!;
  socket.open();
  await waitFor(() => expect(socket.send).toHaveBeenCalled());
  act(() => { socket.serverSend({ setupComplete: {} }); });
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('connected'));
  return { view, socket };
}

beforeEach(() => {
  trackStops.push(vi.fn());
  fakeNow = 1_700_000_000_000;
  vi.spyOn(Date, 'now').mockImplementation(() => fakeNow);
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  FakeWebSocket.latest = null;
  lastProcessor = null;
  deviceChangeHandler = null;
  observed = [];
  trackStops.length = 0;
});

describe('pure measurement helpers', () => {
  it('silence measures exactly zero; constant signal measures itself', () => {
    expect(measureFrame(new Float32Array(100))).toEqual({ rms: 0, peak: 0, meanAbs: 0 });
    const m = measureFrame(constSamples(0.5, 100));
    expect(m.rms).toBeCloseTo(0.5, 6);
    expect(m.peak).toBeCloseTo(0.5, 6);
    expect(m.meanAbs).toBeCloseTo(0.5, 6);
  });

  it('peak catches the loudest sample inside a quiet frame', () => {
    const samples = new Float32Array(100);
    samples[42] = -0.9;
    const m = measureFrame(samples);
    expect(m.peak).toBeCloseTo(0.9, 6);
    expect(m.rms).toBeLessThan(0.2);
  });

  it('normalizeLevel maps RMS to a clamped 0..1 display level, NaN-safe', () => {
    expect(normalizeLevel(0)).toBe(0);
    expect(normalizeLevel(0.05)).toBeCloseTo(0.2, 6);
    expect(normalizeLevel(0.25)).toBe(1);
    expect(normalizeLevel(5)).toBe(1);
    expect(normalizeLevel(Number.NaN)).toBe(0);
    expect(normalizeLevel(-1)).toBe(0);
  });
});

describe('engine measurement integration (synthetic PCM)', () => {
  it('different amplitudes produce different measured levels; silence reads zero', async () => {
    const { view } = await connect();
    driveMic(constSamples(0));
    expect(lastMeasured()?.inputLevel).toBe(0);
    driveMic(constSamples(0.05));
    const quiet = lastMeasured()?.inputLevel as number;
    driveMic(constSamples(0.4));
    const loud = lastMeasured()?.inputLevel as number;
    expect(quiet).toBeGreaterThan(0);
    expect(loud).toBeGreaterThan(quiet);
    expect(loud).toBeGreaterThanOrEqual(0.9);
    view.unmount();
  });

  it('counts processed mic frames and timestamps them; PCM still streams', async () => {
    const { view, socket } = await connect();
    driveMic(constSamples(0.1));
    driveMic(constSamples(0.1));
    driveMic(constSamples(0.1));
    const m = lastMeasured();
    expect(m?.micFrames).toBe(3);
    expect(typeof m?.lastMicFrameTs).toBe('number');
    expect(m?.diagnostics.permission).toBe('granted');
    const audioSends = socket.sentJson().filter((j) => j.realtimeInput?.audio);
    expect(audioSends.length).toBeGreaterThanOrEqual(3);
    view.unmount();
  });

  it('muted mic: no frames counted, no PCM sent, level forced to zero', async () => {
    const { view, socket } = await connect();
    driveMic(constSamples(0.2));
    const framesBefore = lastMeasured()?.micFrames as number;
    const sendsBefore = socket.sentJson().filter((j) => j.realtimeInput?.audio).length;
    fireEvent.click(screen.getByRole('button', { name: 'Mute' }));
    driveMic(constSamples(0.4));
    const m = lastMeasured();
    expect(m?.inputLevel).toBe(0);
    expect(m?.micFrames).toBe(framesBefore);
    expect(m?.voiceActive).toBe(false);
    expect(socket.sentJson().filter((j) => j.realtimeInput?.audio).length).toBe(sendsBefore);
    view.unmount();
  });

  it('turn aggregates accumulate over the utterance and reset at turnComplete', async () => {
    const { view, socket } = await connect();
    for (let i = 0; i < 6; i += 1) driveMic(constSamples(0.2));
    let m = lastMeasured();
    expect(m?.turn.frames).toBeGreaterThanOrEqual(6);
    expect(m?.turn.energy).toBeGreaterThan(0.5);
    // onmessage is async (decode) — flush microtasks so the reset lands
    // before the next driven frame starts the new turn's aggregates.
    await act(async () => { socket.serverSend({ serverContent: { turnComplete: true } }); });
    driveMic(constSamples(0.1));
    m = lastMeasured();
    expect(m?.turn.frames).toBe(1);
    view.unmount();
  });

  it('measures assistant playback level from the decoded PCM, zero after interrupt', async () => {
    const { view, socket } = await connect();
    const loud = new Int16Array(2400).fill(16000); // ≈ 0.49 amplitude
    const bytes = new Uint8Array(loud.buffer);
    let binary = '';
    bytes.forEach((b) => { binary += String.fromCharCode(b); });
    act(() => {
      socket.serverSend({
        serverContent: { modelTurn: { parts: [{ inlineData: { data: btoa(binary), mimeType: 'audio/pcm;rate=24000' } }] } },
      });
    });
    await waitFor(() => expect(lastMeasured()?.outputLevel).toBeGreaterThan(0.3));
    fireEvent.click(screen.getByRole('button', { name: 'Interrupt' }));
    expect(lastMeasured()?.outputLevel).toBe(0);
    view.unmount();
  });

  it('repeated interrupt is safe; stop releases tracks, socket and context', async () => {
    const { view, socket } = await connect();
    driveMic(constSamples(0.2));
    fireEvent.click(screen.getByRole('button', { name: 'Interrupt' }));
    fireEvent.click(screen.getByRole('button', { name: 'Interrupt' }));
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }));
    expect(trackStops[0]).toHaveBeenCalled();
    expect(socket.closed).toBe(true);
    view.unmount();
  });
});

describe('v13.25.2 device honesty', () => {
  it('reports app.device.changed when devices change mid-session', async () => {
    const { view } = await connect();
    expect(deviceChangeHandler).not.toBeNull();
    act(() => { deviceChangeHandler?.(); });
    expect(observed.some((e) => e.type === 'app.device.changed')).toBe(true);
    view.unmount();
  });

  it('unsupported output routing → fallback event + diagnostics flag (never silent)', async () => {
    const { view } = await connect({ outputDeviceId: 'spk-1' });
    const fb = observed.find((e) => e.type === 'app.device.fallback');
    expect(fb?.reason).toBe('output-device-unsupported');
    driveMic(constSamples(0.1));
    expect(lastMeasured()?.diagnostics.outputUnsupported).toBe(true);
    expect(lastMeasured()?.diagnostics.outputFellBack).toBe(true);
    view.unmount();
  });
});

describe('v13.25.2 per-turn contextUpdate', () => {
  it('sends contextUpdate once per changed instruction when supported', async () => {
    const { view, socket } = await connect({ supportsContextUpdate: true });
    fireEvent.click(screen.getByRole('button', { name: 'Push guidance' }));
    const updates = socket.sentJson().filter((j) => j.contextUpdate);
    expect(updates).toHaveLength(1);
    expect(updates[0]!.contextUpdate.systemInstruction.parts[0].text).toBe('GUIDANCE-TEXT');
    // identical text again → deduped (prefix-cache kindness)
    fireEvent.click(screen.getByRole('button', { name: 'Push guidance' }));
    expect(socket.sentJson().filter((j) => j.contextUpdate)).toHaveLength(1);
    view.unmount();
  });

  it('never sends contextUpdate when the model does not support it', async () => {
    const { view, socket } = await connect({ supportsContextUpdate: false });
    fireEvent.click(screen.getByRole('button', { name: 'Push guidance' }));
    expect(socket.sentJson().filter((j) => j.contextUpdate)).toHaveLength(0);
    view.unmount();
  });
});
