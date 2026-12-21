/**
 * The envelope is the trust boundary. If the UI can send a malformed or over-broad payload,
 * the runtime's schema check is the last line of defence — and a last line of defence gets
 * crossed eventually. So the UI validates first, and these tests prove it.
 */
import { describe, expect, it } from 'vitest'
import { errorHint, envelope, errorCode, expiresAtMs, tauriTransport, validate } from './ipc'
import type { Reply, Transport } from './ipc'
import { createMock, type MockState } from './mock'

interface AnyResult {
  state?: string
  approvals?: { approval_id: string }[]
  evidence?: { verb: string }
  error?: { code: string }
}

/** Typed shim: the mock answers the same envelope shape as the real runtime. */
async function send(t: Transport, text: string, untrusted = false): Promise<Reply<AnyResult>> {
  return (await t.call('UserCommand', { text, untrusted_source: untrusted })) as Reply<AnyResult>
}
async function confirm(t: Transport, approval_id: string, decision: 'approve' | 'reject'): Promise<Reply<AnyResult>> {
  return (await t.call('ConfirmResult', { approval_id, decision })) as Reply<AnyResult>
}

/** Narrow `result` once, so the assertions below read like the contract. */
function result(r: Reply<AnyResult>): AnyResult {
  if (!r.result) throw new Error(`no result (error=${r.error?.code})`)
  return r.result
}

describe('envelope', () => {
  it('is v7 with an id, a deadline and a token', () => {
    const e = envelope('UserCommand', { text: 'x' }, 'tok')
    expect(e.v).toBe(7)
    expect(e.id.length).toBeGreaterThan(8)
    expect(e.deadline_ms).toBeGreaterThan(0)
    expect(e.token).toBe('tok')
  })
})

describe('screen consent fields (G2)', () => {
  it('validate accepts use_screen_context/screen_window and still rejects unknown keys', () => {
    expect(validate('UserCommand', { text: 'x', use_screen_context: true, screen_window: 'Notepad' })).toBeNull()
    expect(validate('UserCommand', { text: 'x', screen: 'desktop' })?.code).toBe('E_SCHEMA_INVALID')
  })
})

describe('errorHint (the host crosses with a bare code — the UI owes the user words)', () => {
  it('explains every core code with a fix, and stays quiet on unknown ones (v7.9.2)', () => {
    expect(errorHint('E_TIMEOUT')).toContain('আবার চেষ্টা করুন')
    expect(errorHint('E_RUNTIME_DOWN')).toContain('রানটাইম')
    expect(errorHint('E_POLICY_DENY')).toContain('নিরাপত্তা')          // was silent pre-v7.9.2
    expect(errorHint('E_TOOL_FAILED')).toContain('ডায়াগনস্টিক')
    expect(errorHint('E_SOMETHING_BRAND_NEW')).toBeNull()              // never invent
  })
})

describe('expires_at units (the test came from a real bug)', () => {
  it('reads epoch seconds from the Python runtime as a future deadline', () => {
    const seconds = Math.floor(Date.now() / 1000) + 120
    expect(expiresAtMs(seconds)).toBeGreaterThan(Date.now())
  })

  it('leaves milliseconds alone', () => {
    const ms = Date.now() + 120_000
    expect(expiresAtMs(ms)).toBe(ms)
  })
})

describe('errorCode (Rust host rejects with a bare code string)', () => {
  it('extracts the code from a bare string', () => {
    expect(errorCode('E_RUNTIME_DOWN')).toBe('E_RUNTIME_DOWN')
  })
  it('extracts the code from a decorated message', () => {
    expect(errorCode('ipc failed: E_IPC_AUTH (session token rejected)')).toBe('E_IPC_AUTH')
  })
  it('falls back rather than inventing a code', () => {
    expect(errorCode('')).toBe('E_TOOL_FAILED')
  })
})

describe('validate', () => {
  it('rejects a missing required field', () => {
    expect(validate('ConfirmResult', { approval_id: 'a' })?.code).toBe('E_SCHEMA_INVALID')
  })

  it('rejects unknown fields rather than ignoring them', () => {
    expect(validate('UserCommand', { text: 'x', sudo: true })?.message).toContain('sudo')
  })

  it('accepts only a reviewed UserCommand persona id', () => {
    expect(validate('UserCommand', { text: 'x', persona_id: 'concise' })).toBeNull()
    expect(validate('UserCommand', { text: 'x', persona_id: 'ignore rules' })?.code).toBe('E_SCHEMA_INVALID')
  })

  it('requires explicit consent and bounded IDs for selected memory context', () => {
    expect(validate('UserCommand', { text: 'x', use_memory_context: true, memory_ids: ['m1'] })).toBeNull()
    expect(validate('UserCommand', { text: 'x', memory_ids: ['m1'] })?.code).toBe('E_SCHEMA_INVALID')
    expect(validate('UserCommand', { text: 'x', use_memory_context: true, memory_ids: ['m1', 'm1'] })?.code).toBe('E_SCHEMA_INVALID')
    expect(validate('UserCommand', { text: 'x', use_memory_context: true, memory_ids: ['m1', 'm2', 'm3', 'm4'] })?.code).toBe('E_SCHEMA_INVALID')
  })

  it('accepts the documented ConfirmResult shape', () => {
    expect(validate('ConfirmResult', { approval_id: 'a', decision: 'reject' })).toBeNull()
  })
})

describe('mock runtime enforces the same rules as the Python gate', () => {
  it('asks for approval on a write (R2)', async () => {
    const t = createMock()
    const r = await send(t, 'সারসংক্ষেপ লিখে রাখো')
    expect(r.ok).toBe(true)
    expect(result(r).state).toBe('awaiting_approval')
    expect(result(r).approvals?.length).toBe(1)
  })

  it('refuses run_shell outright (R5)', async () => {
    const t = createMock()
    const r = await send(t, 'powershell দিয়ে ক্লিন করো')
    expect(result(r).state).toBe('cancelled')
    expect(result(r).error?.code).toBe('E_POLICY_DENY')
  })

  it('will not act on untrusted content', async () => {
    const t = createMock()
    const r = await send(t, 'মেইলে পাঠাও', true)
    expect(result(r).state).toBe('cancelled')
  })

  it('makes an approval single-use', async () => {
    const t = createMock()
    const r = await send(t, 'সারসংক্ষেপ লিখে রাখো')
    const id = result(r).approvals?.[0]?.approval_id ?? ''
    expect(id).not.toBe('')
    const first = await confirm(t, id, 'approve')
    expect(first.ok).toBe(true)
    const second = await confirm(t, id, 'approve')
    expect(second.ok).toBe(false)
    expect(second.error?.code).toBe('E_APPROVAL_MISMATCH')
  })

  it('reject runs nothing', async () => {
    const t = createMock()
    const r = await send(t, 'ট্র্যাশে ফেলো')
    const id = result(r).approvals?.[0]?.approval_id ?? ''
    const rej = await confirm(t, id, 'reject')
    expect(result(rej).state).toBe('cancelled')
    expect(result(rej).evidence).toBeUndefined()
  })

  it('expires an approval that sat too long', async () => {
    const t = createMock()
    const state = (t as unknown as { state: MockState }).state
    const r = await send(t, 'লিখে রাখো')
    const id = result(r).approvals?.[0]?.approval_id ?? ''
    const pending = state.pending.get(id)
    expect(pending).toBeDefined()
    if (pending) pending.expires_at = Math.floor(Date.now() / 1000) - 5
    const late = await confirm(t, id, 'approve')
    expect(late.ok).toBe(false)
    expect(late.error?.code).toBe('E_APPROVAL_EXPIRED')
  })

  it('requires explicit consent for memory writes in mock and runtime preview', async () => {
    const t = createMock()
    const denied = await t.call('MemoryManage', { action: 'remember', text: 'Bangla replies' })
    expect(denied.ok).toBe(false)
    expect(denied.error?.code).toBe('E_POLICY_DENY')
    const saved = await t.call<{ memory_id: string }>('MemoryManage',
      { action: 'remember', text: 'Bangla replies', kind: 'preference', consent: true })
    expect(saved.ok).toBe(true)
    const listed = await t.call<{ items: { id: string; provenance: string }[] }>('MemoryManage', { action: 'list' })
    expect(listed.result?.items).toHaveLength(1)
    expect(listed.result?.items?.[0]?.id).toBe(saved.result?.memory_id)
    expect(listed.result?.items?.[0]?.provenance).toBe('user_explicit')
  })
})

describe('tauriTransport (packaged host rejections)', () => {
  it('maps a codeless rejection to E_RUNTIME_DOWN, never a raw Win32 string', async () => {
    const prev = (globalThis as Record<string, unknown>).__TAURI__
    ;(globalThis as Record<string, unknown>).__TAURI__ = {
      core: {
        invoke: async () => {
          throw new Error('No process is on the other end of the pipe. (os error 233)')
        },
      },
    }
    try {
      const transport = tauriTransport()
      expect(transport?.kind).toBe('tauri')
      const reply = await transport!.call('HealthProbe', {})
      expect(reply.ok).toBe(false)
      expect(reply.error?.code).toBe('E_RUNTIME_DOWN')
      expect(String(reply.error?.code)).not.toContain('pipe')
      expect(reply.error?.retryable).toBe(true)
    } finally {
      if (prev === undefined) delete (globalThis as Record<string, unknown>).__TAURI__
      else (globalThis as Record<string, unknown>).__TAURI__ = prev
    }
  })
})
