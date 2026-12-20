import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import MemoryExplorer from './MemoryExplorer'
import type { MemoryItem, Transport } from '../../lib/ipc'

function memoryStub(): { transport: Transport; items: MemoryItem[]; calls: Record<string, unknown>[] } {
  const items: MemoryItem[] = []
  const calls: Record<string, unknown>[] = []
  const transport: Transport = {
    kind: 'mock',
    async call(_op, payload) {
      calls.push(payload)
      const action = payload.action
      if (action === 'list' || action === 'search') {
        const q = String(payload.query ?? '').toLocaleLowerCase()
        const matches = action === 'list' ? items : items.filter((m) => m.text.toLocaleLowerCase().includes(q))
        return { v: 7, id: 'test', ok: true, result: { items: matches } } as never
      }
      if (payload.consent !== true) return { v: 7, id: 'test', ok: false,
        error: { code: 'E_POLICY_DENY', message: 'consent required' } } as never
      if (action === 'remember') {
        const item: MemoryItem = { id: 'm1', kind: String(payload.kind) as MemoryItem['kind'],
          text: String(payload.text), created_at: 1, provenance: 'user_explicit', consent_at: 1 }
        items.unshift(item)
        return { v: 7, id: 'test', ok: true, result: { memory_id: item.id, item } } as never
      }
      return { v: 7, id: 'test', ok: true, result: {} } as never
    },
  }
  return { transport, items, calls }
}

describe('MemoryExplorer consent and provenance', () => {
  it('loads without consent, but disables saving until the user explicitly checks consent', async () => {
    const stub = memoryStub()
    render(<MemoryExplorer transport={stub.transport} />)
    await waitFor(() => expect(stub.calls[0]?.action).toBe('list'))
    expect(screen.getByText(/কোনো স্মৃতি নিজে থেকে প্ল্যানে ঢোকে না/)).toBeTruthy()
    const save = screen.getByRole('button', { name: 'মনে রাখুন' }) as HTMLButtonElement
    fireEvent.change(screen.getByLabelText('নতুন স্মৃতি'), { target: { value: 'আমাকে বাংলায় উত্তর দাও' } })
    expect(save.disabled).toBe(true)
    fireEvent.click(screen.getByRole('checkbox'))
    expect(save.disabled).toBe(false)
    fireEvent.click(save)
    await screen.findByText('আমাকে বাংলায় উত্তর দাও')
    expect(stub.items[0]?.provenance).toBe('user_explicit')
    expect(stub.calls.some((c) => c.action === 'remember' && c.consent === true)).toBe(true)
    expect(screen.getByText(/আপনার স্পষ্ট সম্মতিতে/)).toBeTruthy()
  })

  it('searches explicitly and requires new consent before a delete', async () => {
    const stub = memoryStub()
    stub.items.push({ id: 'saved-1', kind: 'fact', text: 'আমার অফিস ঢাকায়', created_at: 1,
      provenance: 'user_explicit', consent_at: 1 })
    render(<MemoryExplorer transport={stub.transport} />)
    await screen.findByText('আমার অফিস ঢাকায়')
    fireEvent.change(screen.getByLabelText('স্মৃতি খুঁজুন'), { target: { value: 'অফিস' } })
    fireEvent.click(screen.getByRole('button', { name: 'খুঁজুন' }))
    await waitFor(() => expect(stub.calls[stub.calls.length - 1]?.action).toBe('search'))
    fireEvent.click(screen.getByRole('button', { name: 'মুছুন' }))
    expect(screen.getByRole('button', { name: 'সম্মতিসহ মুছুন' }).hasAttribute('disabled')).toBe(true)
    expect(screen.getAllByRole('checkbox')[0]).toBeTruthy()
  })
})

describe('memory edit (v7.6: the user can fix a memory, with a fresh consent)', () => {
  it('fills the form from the item, refuses to save without consent, then sends action edit', async () => {
    const stub = memoryStub()
    stub.items.push({ id: 'saved-9', kind: 'fact', text: 'আমার অফিস ঢাকায়', created_at: 1,
      provenance: 'user_explicit', consent_at: 1 })
    render(<MemoryExplorer transport={stub.transport} />)
    await screen.findByText('আমার অফিস ঢাকায়')
    fireEvent.click(screen.getByRole('button', { name: 'সম্পাদনা' }))
    expect(screen.getByText('স্মৃতি সম্পাদনা')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('স্মৃতি সম্পাদনা'), { target: { value: 'আমার অফিস খুলনায়' } })
    const save = screen.getByRole('button', { name: 'পরিবর্তন সংরক্ষণ' }) as HTMLButtonElement
    expect(save.disabled).toBe(true)                 // consent is re-required for edits too
    fireEvent.click(screen.getByRole('checkbox'))
    expect(save.disabled).toBe(false)
    fireEvent.click(save)
    await waitFor(() => expect(stub.calls.some((c) => c.action === 'edit'
      && c.memory_id === 'saved-9' && c.text === 'আমার অফিস খুলনায়' && c.consent === true)).toBe(true))
  })
})

describe('memory export (P4 gate: inspect, export, delete)', () => {
  it('exports the visible memories as a versioned JSON download', async () => {
    const stub = memoryStub()
    stub.items.push(
      { id: 'm1', kind: 'fact', text: 'আমার অফিস ঢাকায়', created_at: 1700000000,
        provenance: 'user_explicit', consent_at: 1 },
      { id: 'm2', kind: 'preference', text: 'ছোট উত্তর পছন্দ', created_at: 1700000100,
        provenance: 'user_explicit', consent_at: 1 },
    )
    // jsdom has no Blob URL registry — provide just the two statics the export uses.
    const blobs: Blob[] = []
    const revoked: string[] = []
    const originalCreate = (URL as { createObjectURL?: unknown }).createObjectURL
    const originalRevoke = (URL as { revokeObjectURL?: unknown }).revokeObjectURL
    ;(URL as { createObjectURL: (b: Blob) => string }).createObjectURL = (b: Blob) => {
      blobs.push(b); return 'blob:aura-export'
    }
    ;(URL as { revokeObjectURL: (u: string) => void }).revokeObjectURL = (u: string) => { revoked.push(u) }
    const clicked: string[] = []
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) { clicked.push(this.download) })

    try {
      render(<MemoryExplorer transport={stub.transport} />)
      await screen.findByText('আমার অফিস ঢাকায়')
      fireEvent.click(screen.getByRole('button', { name: 'রপ্তানি (JSON)' }))

      expect(clicked).toEqual(['aura-memory-export.json'])
      expect(blobs).toHaveLength(1)
      expect(revoked).toEqual(['blob:aura-export'])
      const payload = JSON.parse(await new Promise<string>((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(String(reader.result))
        reader.onerror = () => reject(reader.error)
        reader.readAsText(blobs[0]!)
      })) as {
        format: string; version: number; count: number; items: { id: string; text: string }[]
      }
      expect(payload.format).toBe('aura-memory-export')
      expect(payload.version).toBe(1)
      expect(payload.count).toBe(2)
      expect(payload.items.map((i) => i.id)).toEqual(['m1', 'm2'])
      expect(payload.items[0]?.text).toBe('আমার অফিস ঢাকায়')
    } finally {
      clickSpy.mockRestore()
      if (originalCreate === undefined) delete (URL as { createObjectURL?: unknown }).createObjectURL
      else (URL as { createObjectURL?: unknown }).createObjectURL = originalCreate
      if (originalRevoke === undefined) delete (URL as { revokeObjectURL?: unknown }).revokeObjectURL
      else (URL as { revokeObjectURL?: unknown }).revokeObjectURL = originalRevoke
    }
  })

  it('keeps export disabled while there is nothing to export', async () => {
    const stub = memoryStub()
    render(<MemoryExplorer transport={stub.transport} />)
    await waitFor(() => expect(stub.calls[0]?.action).toBe('list'))
    const exportBtn = screen.getByRole('button', { name: 'রপ্তানি (JSON)' }) as HTMLButtonElement
    expect(exportBtn.disabled).toBe(true)
  })
})
