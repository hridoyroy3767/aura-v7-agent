/**
 * v13.25.1 — Voice settings made real, shim side:
 *  - /v1/audio/devices: permission probe unlocks ids/labels on a fresh
 *    profile (empty ids before grant), unnamed devices get numbered names,
 *    unselectable empty-id entries are dropped, denial is honest;
 *  - System Status audio counters count REAL level frames (were hardcoded
 *    0/null) and reset per session;
 *  - START AI with voice OFF lands in an honest STOPPED + reason instead of
 *    the old consent ERROR scream.
 * Chain: shim → bridge backend → fake transport.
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
    return { v: 7, id: 'v', op, ok: true, result: { ok: true, configured: false, data: {} } } as never;
  },
};

function bridge() {
  return (window as unknown as { aura: { api(m: string, p: string, b?: unknown): Promise<{ status: number; data: any }> } }).aura;
}

function stubDevices(enumerateResults: unknown[][], probe: () => Promise<unknown>) {
  let round = 0;
  const enumerateDevices = vi.fn(async () => enumerateResults[Math.min(round++, enumerateResults.length - 1)]);
  const getUserMedia = vi.fn(probe);
  vi.stubGlobal('navigator', {
    mediaDevices: { enumerateDevices, getUserMedia },
    hardwareConcurrency: 8,
    platform: 'Win32',
  });
  return { enumerateDevices, getUserMedia };
}

const dev = (kind: string, deviceId: string, label = '') => ({ kind, deviceId, label, groupId: '' });

beforeAll(() => {
  setTransport(stub);
  installGen1Bridge();
});

beforeEach(() => {
  calls.length = 0;
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('audio devices', () => {
  it('probes permission when ids are empty, then numbers unnamed devices', async () => {
    const { getUserMedia } = stubDevices(
      [
        [dev('audioinput', ''), dev('audioinput', ''), dev('audiooutput', '')],
        [dev('audioinput', 'mic-1'), dev('audioinput', 'mic-2'), dev('audiooutput', 'spk-1')],
      ],
      async () => ({ getTracks: () => [{ stop: vi.fn() }] }),
    );
    const r = await bridge().api('GET', '/v1/audio/devices');
    expect(r.status).toBe(200);
    expect(r.data.available).toBe(true);
    expect(r.data.inputs).toEqual([
      { id: 'mic-1', name: 'Microphone' },
      { id: 'mic-2', name: 'Microphone 2' },
    ]);
    expect(r.data.outputs).toEqual([{ id: 'spk-1', name: 'Speaker' }]);
    expect(getUserMedia).toHaveBeenCalledTimes(1);
  });

  it('keeps real labels and skips the probe when ids already exist', async () => {
    const { getUserMedia } = stubDevices(
      [[dev('audioinput', 'm1', 'USB Headset'), dev('audiooutput', 's1', 'HDMI Out')]],
      async () => { throw new Error('probe must not run'); },
    );
    const r = await bridge().api('GET', '/v1/audio/devices');
    expect(r.data.inputs).toEqual([{ id: 'm1', name: 'USB Headset' }]);
    expect(r.data.outputs).toEqual([{ id: 's1', name: 'HDMI Out' }]);
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it('denied probe → honest unavailable with the reason, no fake list', async () => {
    stubDevices(
      [[dev('audioinput', ''), dev('audiooutput', '')]],
      async () => { throw new Error('denied'); },
    );
    const r = await bridge().api('GET', '/v1/audio/devices');
    expect(r.data.available).toBe(false);
    expect(r.data.reason).toContain('allow microphone access');
    expect(r.data.inputs).toEqual([]);
  });
});

describe('status audio counters (were hardcoded 0/null)', () => {
  it('counts real level frames and exposes the last input level', async () => {
    for (let i = 0; i < 3; i += 1) emit('voice', { type: 'level', in: 0.42, out: 0.1 });
    const r = await bridge().api('GET', '/v1/status');
    expect(r.data.audio.frames_received).toBe(3);
    expect(r.data.audio.input_level).toBeCloseTo(0.42, 5);
    expect(r.data.audio.last_frame_age_s).not.toBeNull();
    expect(r.data.audio.last_frame_age_s).toBeLessThan(5);
  });

  it('resets when a new voice session connects', async () => {
    emit('voice', { type: 'level', in: 0.5, out: 0 });
    emit('voice', { type: 'state', state: 'connecting' });
    const r = await bridge().api('GET', '/v1/status');
    expect(r.data.audio.frames_received).toBe(0);
    expect(r.data.audio.last_frame_age_s).toBeNull();
  });
});

describe('START AI with voice OFF', () => {
  it('lands STOPPED with the honest reason instead of an ERROR', async () => {
    await bridge().api('PUT', '/v1/settings', { voice: { enabled: false } });
    const r = await bridge().api('POST', '/v1/agent/start', {});
    expect(r.data.state).toBe('STOPPED');
    expect(r.data.reason).toContain('Voice is off');
  });

  it('with voice ON it proceeds past the gate (no voice-off reason)', async () => {
    await bridge().api('PUT', '/v1/settings', { voice: { enabled: true } });
    const r = await bridge().api('POST', '/v1/agent/start', {});
    expect(r.data.reason ?? '').not.toContain('Voice is off');
  });
});
