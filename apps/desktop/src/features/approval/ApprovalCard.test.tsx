/**
 * The approval card is the screen that decides whether the gate means anything.
 * These tests encode the contract's rules, so a regression fails CI instead of shipping.
 */
import { describe, expect, it, vi } from 'vitest'
import { render, screen, fireEvent, act } from '@testing-library/react'
import ApprovalCard from './ApprovalCard'
import type { ApprovalView } from '../../lib/ipc'

function approval(over: Partial<ApprovalView> = {}): ApprovalView {
  return {
    approval_id: 'a1', verb: 'write_file',
    args: { path: '~/Documents/summary.md', content: 'সারসংক্ষেপ' },
    risk_class: 'R2', expires_at: Date.now() + 120_000, ...over,
  }
}

describe('ApprovalCard', () => {
  it('shows the exact payload, not a summary', () => {
    render(<ApprovalCard approval={approval()} index={0} total={1} onDecide={() => {}} />)
    expect(screen.getByText('path')).toBeTruthy()
    expect(screen.getByText('~/Documents/summary.md')).toBeTruthy()
    expect(screen.getByText('সারসংক্ষেপ')).toBeTruthy()   // the bytes, not a paraphrase
  })

  it('names the consequence in Bangla', () => {
    render(<ApprovalCard approval={approval()} index={0} total={1} onDecide={() => {}} />)
    expect(screen.getByText(/summary\.md লেখা হবে/)).toBeTruthy()
  })

  it('cannot approve a destructive action without the acknowledgement', () => {
    const onDecide = vi.fn()
    const d = approval({ verb: 'trash', risk_class: 'R3', args: { path: '~/Documents/old.pdf' } })
    render(<ApprovalCard approval={d} index={0} total={1} onDecide={onDecide} />)
    const yes = screen.getByRole('button', { name: 'হ্যাঁ, চালাও' }) as HTMLButtonElement
    expect(yes.disabled).toBe(true)
    fireEvent.click(screen.getByRole('checkbox'))
    expect(yes.disabled).toBe(false)
    fireEvent.click(yes)
    expect(onDecide).toHaveBeenCalledWith('a1', 'approve')
  })

  it('R2 does not need the acknowledgement but still asks', () => {
    render(<ApprovalCard approval={approval()} index={0} total={1} onDecide={() => {}} />)
    const yes = screen.getByRole('button', { name: 'হ্যাঁ, চালাও' }) as HTMLButtonElement
    expect(yes.disabled).toBe(false)
    expect(screen.queryByRole('checkbox')).toBeNull()
  })

  it('reject is always available and reports the right decision', () => {
    const onDecide = vi.fn()
    render(<ApprovalCard approval={approval()} index={0} total={1} onDecide={onDecide} />)
    fireEvent.click(screen.getByRole('button', { name: 'না, বাতিল করো' }))
    expect(onDecide).toHaveBeenCalledWith('a1', 'reject')
  })

  it('an expired approval cannot be used', () => {
    const dead = approval({ expires_at: Date.now() - 1000 })
    render(<ApprovalCard approval={dead} index={0} total={1} onDecide={() => {}} />)
    const yes = screen.getByRole('button', { name: 'মেয়াদ শেষ' }) as HTMLButtonElement
    expect(yes.disabled).toBe(true)
  })

  it('counts down and flags expiry without a reload', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-13T10:00:00Z'))
    const soon = approval({ expires_at: Date.now() + 1500 })
    render(<ApprovalCard approval={soon} index={0} total={2} onDecide={() => {}} />)
    expect(screen.getByText(/^\ds$/)).toBeTruthy()
    act(() => { vi.advanceTimersByTime(4000) })   // the component polls every 500 ms
    expect(screen.getAllByText('মেয়াদ শেষ').length).toBeGreaterThan(0)
    vi.useRealTimers()
  })

  it('labels the mock runtime so nobody mistakes it for the real one', () => {
    render(<ApprovalCard approval={approval()} index={0} total={1} onDecide={() => {}} offline />)
    expect(screen.getByText('MOCK')).toBeTruthy()
  })
})

describe('new verbs the contract already had (P5)', () => {
  it('says what a click will hit, by name and window', () => {
    const a = approval({ verb: 'click_element', risk_class: 'R2',
      args: { window: 'Notepad', name: 'Save', control_type: 'button' } })
    render(<ApprovalCard approval={a} index={0} total={1} onDecide={() => {}} />)
    expect(screen.getByText(/Notepad উইন্ডোতে "Save" ক্লিক হবে/)).toBeTruthy()
    expect(screen.getByText('Save')).toBeTruthy()       // the exact accessible name
  })

  it('shows both window and field for set_value', () => {
    const a = approval({ verb: 'set_value', risk_class: 'R2',
      args: { window: 'Notepad', name: 'Text Editor', text: 'নতুন লেখা' } })
    render(<ApprovalCard approval={a} index={0} total={1} onDecide={() => {}} />)
    expect(screen.getByText(/Text Editor" ফিল্ডে লেখা হবে/)).toBeTruthy()
    expect(screen.getByText('নতুন লেখা')).toBeTruthy()
  })

  it('an external send (R4) needs the acknowledgement tick', () => {
    const a = approval({ verb: 'send_message', risk_class: 'R4', args: { draft_id: 'd_abc' } })
    render(<ApprovalCard approval={a} index={0} total={1} onDecide={() => {}} />)
    const yes = screen.getByRole('button', { name: 'হ্যাঁ, চালাও' }) as HTMLButtonElement
    expect(yes.disabled).toBe(true)
  })
})

import UpdateOffer from '../status/UpdateOffer'
import type { Transport } from '../../lib/ipc'

describe('UpdateOffer', () => {
  function stub(reply: { ok: boolean; result?: unknown; error?: { code: string; message?: string } }): Transport {
    return { kind: 'mock', call: async () => ({ v: 7, id: 'x', ok: reply.ok, result: reply.result, error: reply.error }) as never }
  }

  it('shows a refused signature as E_UPGRADE_REFUSED, not a generic failure', async () => {
    const t = stub({ ok: false, error: { code: 'E_UPGRADE_REFUSED', message: 'signature does not match this offer' } })
    render(<UpdateOffer transport={t} />)
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '{"version":"1.2.0","sha256":"x","signature":"ed25519:k:AA"}' } })
    fireEvent.click(screen.getByRole('button', { name: 'অফার যাচাই করো' }))
    expect(await screen.findByText('E_UPGRADE_REFUSED')).toBeTruthy()
    expect(screen.getByText(/signature does not match this offer/)).toBeTruthy()
  })

  it('says a verified offer is not installable in this build', async () => {
    const t = stub({ ok: true, result: { version: '1.2.0', current: '1.1.0', newer: true, key_id: 'k1', installable: false } })
    render(<UpdateOffer transport={t} />)
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '{"version":"1.2.0","sha256":"abcdef0123456789","signature":"ed25519:k:AA"}' } })
    fireEvent.click(screen.getByRole('button', { name: 'অফার যাচাই করো' }))
    expect(await screen.findByText(/নতুন ভার্সন আছে/)).toBeTruthy()
    expect(screen.getByText(/ইনস্টল বন্ধ/)).toBeTruthy()
  })

  it('rejects malformed JSON in the box without calling the runtime', async () => {
    let called = 0
    const t: Transport = { kind: 'mock', call: async () => { called++; return { v: 7, id: 'x', ok: true } as never } }
    render(<UpdateOffer transport={t} />)
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'not json' } })
    fireEvent.click(screen.getByRole('button', { name: 'অফার যাচাই করো' }))
    expect(await screen.findByText('E_SCHEMA_INVALID')).toBeTruthy()
    expect(called).toBe(0)
  })
})
