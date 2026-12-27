/** v13.11 — the voice-path approval bridge.
 *
 * A spoken R2 (explain_screenshot / screen_click / screen_type) arrives from
 * the runtime as `pending_approval` — the runtime parks it on the SAME
 * approval card as typed chat and returns immediately (the bridge deadline is
 * never held). This module is the rendezvous:
 *
 *   VoiceEngine sees `pending_approval` in the ToolInvoke reply
 *     → emits `task.confirmation` (the banner at the top of the window)
 *     → awaits `registerVoiceApproval(approval_id)`
 *   the banner's Allow/Deny → POST /tasks/:id/confirm → ConfirmResult
 *     → backend.ts calls `resolveVoiceApproval(approval_id, reply)`
 *     → the awaiting toolResponse is released with the REAL result, so the
 *       voice model narrates what actually happened — or an honest timeout
 *       when nobody answered (the pending action is then denied, never left
 *       to fire later on its own).
 *
 * The map lives here, not in backend.ts, because the voice ToolInvoke reply
 * reaches VoiceEngine directly (Tauri `invoke('ipc_call')` → Rust → pipe),
 * while the confirm REST handler lives in backend.ts — both must meet.
 */

export const VOICE_APPROVAL_TIMEOUT_MS = 60_000;

type Waiter = { resolve: (value: unknown) => void; timer: ReturnType<typeof setTimeout> };

const waiters = new Map<string, Waiter>();

/** Register the human's pending decision; resolves with the ConfirmResult
 *  reply (success, denial, or an honest timeout object). */
export function registerVoiceApproval(
  approvalId: string,
  timeoutMs: number = VOICE_APPROVAL_TIMEOUT_MS,
): Promise<unknown> {
  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      waiters.delete(approvalId);
      resolve({
        ok: false,
        verb: 'screen',
        error: {
          code: 'E_TIMEOUT',
          message:
            'the approval was not answered in time — nothing was done to the screen',
        },
      });
    }, timeoutMs);
    waiters.set(approvalId, { resolve, timer });
  });
}

/** Hand the ConfirmResult reply (or failure) to the awaiting voice call. */
export function resolveVoiceApproval(approvalId: string, value: unknown): boolean {
  const waiter = waiters.get(approvalId);
  if (!waiter) return false;
  clearTimeout(waiter.timer);
  waiters.delete(approvalId);
  waiter.resolve(value);
  return true;
}

/** Test seam: is anyone waiting on this approval? */
export function voiceApprovalWaiting(approvalId: string): boolean {
  return waiters.has(approvalId);
}
