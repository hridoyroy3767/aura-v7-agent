/**
 * v13.25.1 — Settings → Voice wiring at the engine level:
 *  - the picked microphone is requested with an EXACT deviceId constraint;
 *  - a missing/unplugged pick falls back to the system default AND reports
 *    app.device.fallback (never a silent wrong-mic session);
 *  - the picked speaker routes playback via AudioContext.setSinkId when the
 *    host supports it (feature-detected, failure keeps the default);
 *  - barge-in toggle OFF keeps playback running through a server interrupt;
 *    the explicit interrupt() action always cuts playback.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useLiveVoice } from './use-live-voice';

class FakeWebSocket {
  static latest: FakeWebSocket | null = null;
  static readonly OPEN = 1;
  readyState = 0;
  send = vi.fn();
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  constructor(readonly url: string) { FakeWebSocket.latest = this; }
  close() { this.readyState = 3; }
  open() { this.readyState = FakeWebSocket.OPEN; this.onopen?.(new Event('open')); }
  serverSend(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) } as MessageEvent);
  }
}

interface FakeNode {
  connect: ReturnType<typeof vi.fn>;
  disconnect: ReturnType<typeof vi.fn>;
  start: ReturnType<typeof vi.fn>;
  stop: ReturnType<typeof vi.fn>;
  buffer: unknown;
  onended: (() => void) | null;
}
const playedNodes: FakeNode[] = [];
const setSinkId = vi.fn(async () => {});

class FakeAudioContext {
  state = 'running';
  sampleRate = 48_000;
  currentTime = 0;
  destination = {};
  resume = vi.fn(async () => {});
  close = vi.fn(async () => {});
  setSinkId = setSinkId;
  createBuffer(_ch: number, count: number, rate: number) {
    return { duration: count / rate, getChannelData: () => new Float32Array(count) };
  }
  createBufferSource(): FakeNode {
    const node: FakeNode = {
      connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn(),
      buffer: null, onended: null,
    };
    playedNodes.push(node);
    return node;
  }
  createMediaStreamSource() { return { connect: vi.fn(), disconnect: vi.fn() }; }
  createScriptProcessor() { return { connect: vi.fn(), disconnect: vi.fn(), onaudioprocess: null }; }
  createGain() { return { gain: { value: 0 }, connect: vi.fn(), disconnect: vi.fn() }; }
}

type Observed = { type: string; reason?: string };
let observed: Observed[] = [];

interface HarnessOpts {
  inputDeviceId?: string | null;
  outputDeviceId?: string | null;
  allowInterruption?: boolean;
}
function VoiceHarness(opts: HarnessOpts) {
  const voice = useLiveVoice({ onEvent: (event) => { observed.push(event as Observed); } });
  return <>
    <button onClick={() => voice.start({
      url: 'wss://generativelanguage.googleapis.com/ws/live?access_token=tok',
      direct: true,
      setup: { model: 'models/gemini-3.8-live' },
      inputDeviceId: opts.inputDeviceId ?? null,
      outputDeviceId: opts.outputDeviceId ?? null,
      allowInterruption: opts.allowInterruption,
    })}>Connect</button>
    <button onClick={() => voice.interrupt()}>Interrupt now</button>
    <span role="status">{voice.status}</span>
  </>;
}

const fakeStream = () => ({ getTracks: () => [], getAudioTracks: () => [] });

async function connectAndActivate(opts: HarnessOpts) {
  const view = render(<VoiceHarness {...opts} />);
  fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
  await waitFor(() => expect(FakeWebSocket.latest).not.toBeNull());
  const socket = FakeWebSocket.latest!;
  socket.open();
  await waitFor(() => expect(socket.send).toHaveBeenCalled());
  socket.serverSend({ setupComplete: {} });
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('connected'));
  return { view, socket };
}

async function speakOneClip(socket: FakeWebSocket) {
  // one 24kHz PCM clip: 240 samples of silence-ish data, base64 int16
  const bytes = new Uint8Array(240 * 2);
  let binary = '';
  bytes.forEach((b) => { binary += String.fromCharCode(b); });
  socket.serverSend({
    serverContent: { modelTurn: { parts: [{ inlineData: { data: btoa(binary), mimeType: 'audio/pcm;rate=24000' } }] } },
  });
  // the WS handler is async (decode → play) — wait until the node exists
  await waitFor(() => expect(playedNodes.length).toBeGreaterThan(0));
}

afterEach(() => {
  vi.unstubAllGlobals();
  FakeWebSocket.latest = null;
  playedNodes.length = 0;
  observed = [];
  setSinkId.mockClear();
});

function stubMedia(getUserMedia: ReturnType<typeof vi.fn>) {
  vi.stubGlobal('WebSocket', FakeWebSocket);
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } });
  vi.stubGlobal('AudioContext', FakeAudioContext);
}

describe('v13.25.1 device picks', () => {
  it('requests the picked microphone with an exact deviceId constraint', async () => {
    const getUserMedia = vi.fn(async () => fakeStream());
    stubMedia(getUserMedia);
    const { view } = await connectAndActivate({ inputDeviceId: 'mic-42' });
    expect(getUserMedia).toHaveBeenCalledWith({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, deviceId: { exact: 'mic-42' } },
    });
    view.unmount();
  });

  it('falls back to the default mic with a fallback notice when the pick is gone', async () => {
    const over = new Error('no such device'); over.name = 'OverconstrainedError';
    const getUserMedia = vi.fn()
      .mockRejectedValueOnce(over)
      .mockResolvedValue(fakeStream());
    stubMedia(getUserMedia);
    const { view } = await connectAndActivate({ inputDeviceId: 'gone-mic' });
    expect(getUserMedia).toHaveBeenCalledTimes(2);
    const second = (getUserMedia.mock.calls[1] as [{ audio: Record<string, unknown> }])[0];
    expect(second.audio.deviceId).toBeUndefined();
    expect(observed.some((e) => e.type === 'app.device.fallback')).toBe(true);
    view.unmount();
  });

  it('routes playback to the picked speaker via setSinkId when supported', async () => {
    stubMedia(vi.fn(async () => fakeStream()));
    const { view } = await connectAndActivate({ outputDeviceId: 'spk-7' });
    expect(setSinkId).toHaveBeenCalledWith('spk-7');
    view.unmount();
  });

  it('never calls setSinkId without a pick (system default stays untouched)', async () => {
    stubMedia(vi.fn(async () => fakeStream()));
    const { view } = await connectAndActivate({});
    expect(setSinkId).not.toHaveBeenCalled();
    view.unmount();
  });
});

describe('v13.25.1 barge-in', () => {
  it('server interrupt cuts playback when barge-in is ON (default)', async () => {
    stubMedia(vi.fn(async () => fakeStream()));
    const { view, socket } = await connectAndActivate({});
    await speakOneClip(socket);
    socket.serverSend({ serverContent: { interrupted: true } });
    await waitFor(() => expect(playedNodes[0]!.stop).toHaveBeenCalled());
    view.unmount();
  });

  it('server interrupt does NOT cut playback when barge-in is OFF', async () => {
    stubMedia(vi.fn(async () => fakeStream()));
    const { view, socket } = await connectAndActivate({ allowInterruption: false });
    await speakOneClip(socket);
    socket.serverSend({ serverContent: { interrupted: true } });
    // give the handler a tick — stop must still be untouched
    await new Promise((r) => setTimeout(r, 30));
    expect(playedNodes[0]!.stop).not.toHaveBeenCalled();
    view.unmount();
  });

  it('explicit interrupt() cuts playback even when the toggle is OFF', async () => {
    stubMedia(vi.fn(async () => fakeStream()));
    const { view, socket } = await connectAndActivate({ allowInterruption: false });
    await speakOneClip(socket);
    fireEvent.click(screen.getByRole('button', { name: 'Interrupt now' }));
    expect(playedNodes[0]!.stop).toHaveBeenCalled();
    view.unmount();
  });
});
