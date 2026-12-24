/**
 * v13.11 — the voice-path approval bridge (the fix for "it still cannot SEE
 * the screen"): a spoken R2 parks on the Allow/Deny banner, the human's
 * decision is handed back to the voice model as the REAL result, and an
 * unanswered card times out into an honest denial — never a silent hang and
 * never a late ghost action.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@tauri-apps/api/core', () => ({
  invoke: vi.fn().mockResolvedValue({}),
}));

import { invoke } from '@tauri-apps/api/core';
import { resolveVoiceApproval, voiceApprovalWaiting } from './voice-approvals';
import { awaitVoiceApproval } from './VoiceEngine';
import { subscribe } from './events';

const pending = {
  ok: true,
  verb: 'screen_click',
  task_id: 't1',
  pending_approval: true,
  approvals: [{
    approval_id: 'ap-voice-1',
    verb: 'screen_click',
    args: { target: 'ওই বাটনে' },
    risk_class: 'R2',
    expires_at: 4102444800,
  }],
};

describe('voice approval rendezvous', () => {
  beforeEach(() => vi.clearAllMocks());
  afterEach(() => vi.useRealTimers());

  it('passes a non-pending reply straight through to the model', async () => {
    const plain = { ok: true, verb: 'get_volume', result: { data: { level: 40 } } };
    await expect(awaitVoiceApproval(plain)).resolves.toBe(plain);
    expect(voiceApprovalWaiting('ap-voice-1')).toBe(false);
  });

  it('emits the SAME confirmation banner as typed chat and waits for the human', async () => {
    const seen: Array<{ type?: string; payload?: { task_id: string; question: string } }> = [];
    const off = subscribe('events', (e) => seen.push(JSON.parse(e.data)));
    const waiting = awaitVoiceApproval(pending);
    expect(voiceApprovalWaiting('ap-voice-1')).toBe(true);
    expect(seen).toHaveLength(1);
    const first = seen[0]!;
    expect(first.type).toBe('task.confirmation');
    const evt = first as { payload: { task_id: string; question: string } };
    expect(evt.payload.task_id).toBe('ap-voice-1');
    expect(evt.payload.question).toContain('screen_click');
    expect(evt.payload.question).toContain('ওই বাটনে');   // the EXACT args, never hidden
    // the human presses Allow → the confirm REST resolves the waiter
    const confirmReply = { ok: true, result: { task_id: 't1', state: 'completed', evidence: { verb: 'screen_click', data: { clicked: true } } } };
    expect(resolveVoiceApproval('ap-voice-1', confirmReply)).toBe(true);
    await expect(waiting).resolves.toBe(confirmReply);
    expect(voiceApprovalWaiting('ap-voice-1')).toBe(false);
    off();
  });

  it('a denial reaches the model as the honest result it is', async () => {
    const waiting = awaitVoiceApproval(pending);
    const denied = { ok: false, result: { task_id: 't1', state: 'cancelled', decision: 'deny' } };
    resolveVoiceApproval('ap-voice-1', denied);
    await expect(waiting).resolves.toBe(denied);
  });

  it('times out into an honest E_TIMEOUT and cancels the parked action', async () => {
    vi.useFakeTimers();
    const waiting = awaitVoiceApproval(pending);
    await vi.advanceTimersByTimeAsync(60_001);
    const out = await waiting as { ok: boolean; error?: { code?: string; message?: string } };
    expect(out.ok).toBe(false);
    expect(out.error?.code).toBe('E_TIMEOUT');
    expect(out.error?.message).toContain('nothing was done');
    // the parked action is denied so a late banner click can never fire it
    expect(invoke).toHaveBeenCalledWith('ipc_call', {
      op: 'ConfirmResult',
      payload: { approval_id: 'ap-voice-1', decision: 'deny' },
    });
    expect(voiceApprovalWaiting('ap-voice-1')).toBe(false);
  });

  it('resolve with nobody waiting is a no-op, not a crash', () => {
    expect(resolveVoiceApproval('never-registered', { ok: true })).toBe(false);
  });

  it('a second resolve cannot double-release the same approval', async () => {
    const waiting = awaitVoiceApproval(pending);
    expect(resolveVoiceApproval('ap-voice-1', { ok: true, result: { n: 1 } })).toBe(true);
    expect(resolveVoiceApproval('ap-voice-1', { ok: true, result: { n: 2 } })).toBe(false);
    const out = await waiting as { result?: { n?: number } };
    expect(out.result?.n).toBe(1);
  });
});
