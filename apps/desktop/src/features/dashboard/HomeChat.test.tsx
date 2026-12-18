import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { Transport } from '../../lib/ipc'
import { HomeChat, HomeNotes } from './HomeChat'

const awaitingPlan = {
  task_id: 'task-1',
  state: 'awaiting_approval',
  plan: {
    provider: 'mock',
    steps: [
      { verb: 'read_file', args: { path: '~/notes.txt' }, verdict: 'ALLOW', risk_class: 'R0', scope: 'r0' },
      { verb: 'write_file', args: { path: '~/summary.md' }, verdict: 'CONFIRM', risk_class: 'R2', scope: 'r2' },
    ],
    blocked: ['run_shell: সম্পূর্ণ নিষিদ্ধ — এই verb কখনো চলে না'],
    question: null,
    needs_approval: 1,
    denied: 0,
  },
  approvals: [{ approval_id: 'a1', verb: 'write_file', args: {}, risk_class: 'R2', expires_at: 1_766_000_000 }],
}

const completedPlan = {
  task_id: 'task-2',
  state: 'completed',
  plan: {
    provider: 'mock',
    steps: [{ verb: 'read_file', args: {}, verdict: 'ALLOW', risk_class: 'R0', scope: 'r0' }],
    blocked: [],
    question: null,
    needs_approval: 0,
    denied: 0,
  },
  results: [{ verb: 'read_file', ok: true, data: { path: '~/notes.txt' }, ms: 12, verified: true }],
}

function transport(kind: Transport['kind'], handler: (op: string, payload: Record<string, unknown>) => unknown): { transport: Transport; call: ReturnType<typeof vi.fn> } {
  const call = vi.fn(async (op: string, payload: Record<string, unknown>) => handler(op, payload))
  return { transport: { kind, call: call as unknown as Transport['call'] }, call }
}

describe('AURA side chat box', () => {
  it('greets with SYSTEM READY and labels the mode instead of inventing a conversation', () => {
    const { transport: t } = transport('tauri', () => ({ v: 7, id: 'x', ok: true, result: {} }))
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)

    expect(screen.getByText('SYSTEM READY')).toBeTruthy()
    expect(screen.getByText(/AURA তোমার ব্যক্তিগত সহকারী/)).toBeTruthy()
    expect(screen.getByText('AURA HOST')).toBeTruthy()
    expect(screen.queryByText(/সম্পন্ন/)).toBeNull()
  })

  it('says MOCK out loud in browser preview', () => {
    const { transport: t } = transport('mock', () => ({ v: 7, id: 'x', ok: true, result: {} }))
    render(<HomeChat transport={t} offline onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)
    expect(screen.getByText('MOCK · ডেমো উত্তর')).toBeTruthy()
  })

  it('sends a message and replies only with what the runtime returned, pointing at the approval card', async () => {
    const { transport: t, call } = transport('tauri', () => ({ v: 7, id: 'r1', op: 'UserCommand', ok: true, result: awaitingPlan }))
    const navigate = vi.fn()
    render(<HomeChat transport={t} offline={false} onNavigate={navigate} onOpenVoice={vi.fn()} />)

    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'নোট পড়ে সারসংক্ষেপ লিখো' } })
    fireEvent.click(screen.getByRole('button', { name: 'বার্তা পাঠাও' }))

    expect(await screen.findByText('নোট পড়ে সারসংক্ষেপ লিখো')).toBeTruthy()
    expect(await screen.findByText(/২ ধাপের পরিকল্পনা · ALLOW ১ · CONFIRM ১ · DENY ০/)).toBeTruthy()
    expect(screen.getByText(/run_shell: সম্পূর্ণ নিষিদ্ধ/)).toBeTruthy()
    expect(screen.getByText(/১টি ধাপে তোমার অনুমোদন লাগবে/)).toBeTruthy()
    expect(screen.getByText(/কিছুই এখনো চলেনি/)).toBeTruthy()

    expect(call).toHaveBeenCalledWith('UserCommand', expect.objectContaining({
      text: 'নোট পড়ে সারসংক্ষেপ লিখো', lang: 'bn',
    }))

    fireEvent.click(screen.getByRole('button', { name: /কমান্ড সেন্টারে সিদ্ধান্ত নাও/ }))
    expect(navigate).toHaveBeenCalledWith('assistant')
  })

  it('shows the completion evidence the runtime reported', async () => {
    const { transport: t } = transport('tauri', () => ({ v: 7, id: 'r2', op: 'UserCommand', ok: true, result: completedPlan }))
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)

    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'নোটটা পড়ো' } })
    fireEvent.click(screen.getByRole('button', { name: 'বার্তা পাঠাও' }))

    expect(await screen.findByText(/✓ সম্পন্ন — read_file/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /কমান্ড সেন্টারে সিদ্ধান্ত নাও/ })).toBeNull()
  })

  it('surfaces the error code instead of pretending the task ran', async () => {
    const { transport: t } = transport('tauri', () => ({
      v: 7, id: 'r3', op: 'UserCommand', ok: false,
      error: { code: 'E_TIMEOUT', message: 'সময় শেষ হয়েছে' },
    }))
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)

    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'কিছু করো' } })
    fireEvent.click(screen.getByRole('button', { name: 'বার্তা পাঠাও' }))

    expect(await screen.findByText(/E_TIMEOUT — সময় শেষ হয়েছে/)).toBeTruthy()
    expect(screen.queryByText(/✓ সম্পন্ন/)).toBeNull()
  })

  it('shows a typing indicator while the plan is pending and removes it after the reply', async () => {
    let settle: (reply: unknown) => void = () => {}
    const pending = new Promise((resolve) => { settle = resolve })
    const { transport: t } = transport('tauri', () => pending)
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)

    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'পড়ো' } })
    fireEvent.click(screen.getByRole('button', { name: 'বার্তা পাঠাও' }))

    const typing = await screen.findByRole('status')
    expect(typing.textContent).toContain('AURA পরিকল্পনা করছে')

    settle({ v: 7, id: 'r4', op: 'UserCommand', ok: true, result: completedPlan })
    await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
    expect(await screen.findByText(/✓ সম্পন্ন — read_file/)).toBeTruthy()
  })

  it('opens live voice from the composer button', () => {
    const { transport: t } = transport('tauri', () => ({ v: 7, id: 'x', ok: true, result: {} }))
    const openVoice = vi.fn()
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={openVoice} />)
    fireEvent.click(screen.getByRole('button', { name: 'লাইভ ভয়েস খোলো' }))
    expect(openVoice).toHaveBeenCalledTimes(1)
  })
})

describe('AURA notes tab', () => {
  it('lists only user-saved notes', async () => {
    const { transport: t, call } = transport('tauri', () => ({
      v: 7, id: 'n1', op: 'MemoryManage', ok: true,
      result: { items: [{ id: 'm1', kind: 'fact', text: 'AURA-র ড্যাশবোর্ড কাজ চলছে', created_at: 1, provenance: 'user_explicit', consent_at: 1 }] },
    }))
    render(<HomeNotes transport={t} onNavigate={vi.fn()} />)
    expect(await screen.findByText('AURA-র ড্যাশবোর্ড কাজ চলছে')).toBeTruthy()
    expect(call).toHaveBeenCalledWith('MemoryManage', { action: 'list' })
  })

  it('reports a failed read instead of showing an empty list', async () => {
    const { transport: t } = transport('tauri', () => ({ v: 7, id: 'n2', op: 'MemoryManage', ok: false, error: { code: 'E_TOOL_FAILED' } }))
    render(<HomeNotes transport={t} onNavigate={vi.fn()} />)
    expect(await screen.findByRole('alert')).toBeTruthy()
  })
})
