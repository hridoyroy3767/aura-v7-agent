import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import type { MemoryItem, Transport } from '../../lib/ipc'
import { WorldPanel } from './HomeDashboard'

const savedMemory: MemoryItem = {
  id: 'memory-1',
  kind: 'project',
  text: 'AURA-র নতুন ড্যাশবোর্ডের কাজ চলছে।',
  created_at: 1_766_000_000,
  provenance: 'user_explicit',
  consent_at: 1_766_000_000,
}

describe('AURA home world panel', () => {
  it('shows only user-saved memory and is honest that daily web picks are not available', async () => {
    const call = vi.fn(async () => ({
      v: 7 as const, id: 'memory-list', op: 'MemoryManage' as const, ok: true,
      result: { items: [savedMemory] },
    })) as unknown as Transport['call']
    const transport: Transport = { kind: 'tauri', call }
    render(<WorldPanel transport={transport} onNavigate={vi.fn()} />)

    expect(await screen.findByText(savedMemory.text)).toBeTruthy()
    expect(screen.getByText('তুমি যোগ করেছ')).toBeTruthy()
    expect(screen.getByText('Daily web brief এখনো চালু নয়')).toBeTruthy()
    expect(screen.queryByText(/picked from the web/i)).toBeNull()
    expect(call).toHaveBeenCalledWith('MemoryManage', { action: 'list' })
  })

  it('opens the memory view when a saved card is selected', async () => {
    const navigate = vi.fn()
    const call = vi.fn(async () => ({
      v: 7 as const, id: 'memory-list', op: 'MemoryManage' as const, ok: true,
      result: { items: [savedMemory] },
    })) as unknown as Transport['call']
    const transport: Transport = { kind: 'tauri', call }
    render(<WorldPanel transport={transport} onNavigate={navigate} />)
    fireEvent.click(await screen.findByRole('button', { name: /AURA-র নতুন ড্যাশবোর্ডের কাজ চলছে/ }))
    expect(navigate).toHaveBeenCalledWith('memory')
  })

  it('reports a failed memory read instead of replacing it with invented cards', async () => {
    const transport: Transport = {
      kind: 'tauri',
      call: vi.fn(async () => ({
        v: 7 as const, id: 'memory-list', op: 'MemoryManage' as const, ok: false,
        error: { code: 'E_TOOL_FAILED' },
      })),
    }
    render(<WorldPanel transport={transport} onNavigate={vi.fn()} />)
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(screen.queryByText(savedMemory.text)).toBeNull()
  })
})
