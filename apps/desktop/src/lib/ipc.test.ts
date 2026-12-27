/**
 * The envelope is the trust boundary. If the UI can send a malformed or over-broad payload,
 * the runtime's schema check is the last line of defence — and a last line of defence gets
 * crossed eventually. So the UI validates first, and these tests prove it.
 */
import { describe, expect, it } from 'vitest'
import { errorHint, envelope, errorCode, expiresAtMs, tauriTransport, validate } from './ipc'
import { createMock } from './mock'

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
    expect(errorHint('E_TIMEOUT')).toContain('try again')
    expect(errorHint('E_RUNTIME_DOWN')).toContain('runtime')
    expect(errorHint('E_POLICY_DENY')).toContain('safety policy')       // was silent pre-v7.9.2
    expect(errorHint('E_TOOL_FAILED')).toContain('run diagnostics')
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

describe('outside the desktop app there is no engine — and no pretending', () => {
  it('every op answers with one honest E_NO_BACKEND instead of a fake result', async () => {
    const t = createMock()
    for (const [op, payload] of [
      ['UserCommand', { text: 'write a summary' }],
      ['HealthProbe', {}],
      ['MemoryManage', { action: 'list' }],
    ] as const) {
      const r = await t.call(op, payload as Record<string, unknown>)
      expect(r.ok).toBe(false)
      expect(r.error?.code).toBe('E_NO_BACKEND')
      expect(r.error?.message).toContain('installed desktop app')
    }
  })

  it('is labelled kind: mock so the UI can show where it runs', () => {
    expect(createMock().kind).toBe('mock')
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
