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
  PERMANENT_CLOSE_CODES,
  isPermanentVoiceError,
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
  // v13.26.40 VOICE-01 — the supervisor NEVER gives up on network-class
  // failures (retries until STOP AI); backoff grows then PLATEAUS at 30s.
  it('grows, plateaus at 30s, and never runs out', () => {
    expect(nextReconnectDelayMs(0)).toBe(1000);
    expect(nextReconnectDelayMs(1)).toBe(2000);
    expect(nextReconnectDelayMs(2)).toBe(4000);
    expect(nextReconnectDelayMs(4)).toBe(16000);
    expect(nextReconnectDelayMs(5)).toBe(30000);
    expect(nextReconnectDelayMs(99)).toBe(30000);     // plateau, not exhaustion
    expect(nextReconnectDelayMs(100000)).toBe(30000);
    expect(nextReconnectDelayMs(-3)).toBe(1000);
  });

  it('classifies permanent refusals apart from network hiccups', () => {
    expect(PERMANENT_CLOSE_CODES.has(1008)).toBe(true);
    expect(PERMANENT_CLOSE_CODES.has(4401)).toBe(true);
    expect(PERMANENT_CLOSE_CODES.has(4403)).toBe(true);
    expect(PERMANENT_CLOSE_CODES.has(1006)).toBe(false);  // abnormal closure = retryable
    expect(isPermanentVoiceError(new Error('Request failed with status 401'))).toBe(true);
    expect(isPermanentVoiceError(new Error('API key not valid. Please pass a valid API key.'))).toBe(true);
    expect(isPermanentVoiceError(new Error('network unreachable'))).toBe(false);
    expect(isPermanentVoiceError(new Error('mint timed out'))).toBe(false);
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

  it('v13.26.40 — a long outage says network unavailable, still trying', () => {
    const out = describeVoiceEvent({ type: 'app.reconnecting', reason: 'socket-closed', attempt: 7 });
    expect(out).not.toBeNull();
    expect(out!.patch.running).toBeUndefined();          // supervisor alive — NOT off
    expect(String(out!.patch.detail)).toContain('Network unavailable');
    expect(String(out!.patch.detail)).toContain('attempt 7');
  });

  it('v13.26.42 app.speaker captions the gate verdict without stopping the session', () => {
    const unknown = describeVoiceEvent({ type: 'app.speaker', verdict: 'unknown', score: 0.21 });
    expect(unknown).not.toBeNull();
    expect(unknown!.patch.running).toBeUndefined();
    expect(unknown!.patch.state).toBeUndefined();       // session keeps its state
    expect(String(unknown!.patch.detail)).toContain('Another voice');

    const grey = describeVoiceEvent({ type: 'app.speaker', verdict: 'grey', score: 0.48 });
    expect(String(grey!.patch.detail)).toContain('say it again');

    const unavailable = describeVoiceEvent({ type: 'app.speaker', verdict: 'unavailable', score: null });
    expect(String(unavailable!.patch.detail)).toContain('not sent');
  });

  it('app.reconnected returns to listening', () => {
    const out = describeVoiceEvent({ type: 'app.reconnected' });
    expect(out!.patch.state).toBe('listening');
    expect(out!.patch.running).toBeUndefined();
  });
});
