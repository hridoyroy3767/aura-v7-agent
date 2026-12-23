/**
 * The no-engine transport — used only when AURA is opened in a plain browser.
 *
 * Why this exists: the agent engine lives in the installed desktop app (the Tauri host and
 * the Python runtime behind it). A browser tab has neither. Earlier versions of AURA shipped
 * a fake in-browser engine here; the final version does not pretend — every operation answers
 * with one clear, honest error instead.
 *
 * The installed app never reaches this code path (the Tauri transport comes first).
 */
import type { Op, Reply, Transport } from './ipc'
import { newId } from './ipc'

export function createMock(): Transport {
  return {
    kind: 'mock',
    async call<T = unknown>(op: Op): Promise<Reply<T>> {
      return {
        v: 7,
        id: newId(),
        op,
        ok: false,
        error: {
          code: 'E_NO_BACKEND',
          message: 'AURA runs as the installed desktop app — this browser has no agent engine.',
        },
      }
    },
  }
}
