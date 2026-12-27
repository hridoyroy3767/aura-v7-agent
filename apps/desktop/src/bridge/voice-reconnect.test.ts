/**
 * v13.25.13 — session-resumption supervisor pins (the field "voice stops
 * mid-conversation" fix): the pure helpers that decide handles/backoff and
 * the UI captions for the reconnecting/reconnected states. The socket
 * choreography itself lives in createLiveVoice (closure) and is covered by
 * the diagnostics suites; these pins keep the DECISIONS honest: a stale or
 * empty handle is never resumed, backoff is bounded, and a reconnect never
 * reports the session as off/dead to the user.
 */
import { describe, expect, it } from 'vitest';
import { describeVoiceEvent } from './VoiceEngine';
import {
  MAX_RECONNECT_ATTEMPTS,
  nextReconnectDelayMs,
  resumptionHandleFromEvent,
} from '../features/voice/use-live-voice';

describe('resumptionHandleFromEvent', () => {
  it('takes the handle only from a resumable update', () => {
    expect(resumptionHandleFromEvent({
      type: 'x',
      sessionResumptionUpdate: { resumable: true, newHandle: 'H1' },
    })).toBe('H1');
  });

  it('never resumes from a non-resumable or empty update', () => {
    expect(resumptionHandleFromEvent({
      type: 'x',
      sessionResumptionUpdate: { resumable: false, newHandle: 'H1' },
    })).toBeNull();
    expect(resumptionHandleFromEvent({
      type: 'x',
      sessionResumptionUpdate: { resumable: true, newHandle: '' },
    })).toBeNull();
    expect(resumptionHandleFromEvent({ type: 'x' })).toBeNull();
    expect(resumptionHandleFromEvent({
      type: 'x',
      serverContent: { turnComplete: true },
    })).toBeNull();
  });
});

describe('reconnect backoff', () => {
  it('is bounded and clamps runaway attempts', () => {
    expect(MAX_RECONNECT_ATTEMPTS).toBe(5);
    expect(nextReconnectDelayMs(0)).toBe(1000);
    expect(nextReconnectDelayMs(1)).toBe(2000);
    expect(nextReconnectDelayMs(2)).toBe(4000);
    expect(nextReconnectDelayMs(4)).toBe(16000);
    expect(nextReconnectDelayMs(99)).toBe(16000);
    expect(nextReconnectDelayMs(-3)).toBe(1000);
  });
});

describe('reconnect captions never claim the session died', () => {
  it('app.reconnecting keeps running and says reconnecting', () => {
    const out = describeVoiceEvent({ type: 'app.reconnecting', reason: 'goaway', attempt: 1 });
    expect(out).not.toBeNull();
    expect(out!.patch.running).toBeUndefined();          // NOT switched off
    expect(out!.patch.state).toBe('connecting');
    expect(String(out!.patch.detail)).toContain('reconnecting');
  });

  it('app.reconnected returns to listening', () => {
    const out = describeVoiceEvent({ type: 'app.reconnected' });
    expect(out!.patch.state).toBe('listening');
    expect(out!.patch.running).toBeUndefined();
  });
});
