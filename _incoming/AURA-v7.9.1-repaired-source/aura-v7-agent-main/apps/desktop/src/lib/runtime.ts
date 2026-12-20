/**
 * Transport to the *real* Python runtime, for development (`npm run dev`).
 *
 * In the shipped app the path is: WebView → Tauri `invoke('ipc_call')` → Rust host → named
 * pipe → runtime. Here there is no Tauri host, so the dev server exposes the same bridge on
 * loopback HTTP and Vite proxies `/ipc` to it (see vite.config.ts). Same envelope, same token,
 * same code paths in Python — only the carrier differs.
 *
 * Absent in a production build: `import.meta.env.DEV` is false there, so this returns null and
 * the app falls back to the mock with a visible MOCK badge.
 */
import type { Op, Reply, Transport } from './ipc'
import { envelope, newId, validate } from './ipc'

export function isDev(): boolean {
  return Boolean((import.meta as unknown as { env?: { DEV?: boolean } }).env?.DEV)
}

async function getToken(): Promise<string | null> {
  try {
    const r = await fetch('/session-token', { cache: 'no-store' })
    if (!r.ok) return null
    const j = (await r.json()) as { token?: string }
    return j.token ?? null
  } catch {
    return null
  }
}

export async function runtimeTransport(): Promise<Transport | null> {
  if (!isDev()) return null
  const token = await getToken()
  if (!token) return null                      // runtime not running → shell shows safe mode

  return {
    kind: 'runtime',
    async call<T>(op: Op, payload: Record<string, unknown>): Promise<Reply<T>> {
      const err = validate(op, payload)
      if (err) return { v: 7, id: newId(), op, ok: false, error: err }
      try {
        const res = await fetch('/ipc', {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify(envelope(op, payload, token)),
        })
        if (!res.ok) return { v: 7, id: newId(), op, ok: false, error: { code: 'E_RUNTIME_DOWN' } }
        return (await res.json()) as Reply<T>
      } catch {
        return { v: 7, id: newId(), op, ok: false, error: { code: 'E_RUNTIME_DOWN', retryable: true } }
      }
    },
  }
}
