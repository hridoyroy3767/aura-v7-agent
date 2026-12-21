import { afterEach, describe, expect, it } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import MemoryGraph, { graphLayout } from './MemoryGraph'
import type { MemoryItem, Transport } from '../../lib/ipc'

afterEach(() => localStorage.clear())

const ITEMS: MemoryItem[] = [
  { id: 'm1', kind: 'fact', text: 'দোকান সাতক্ষীরায়', created_at: 1, provenance: 'user_explicit', consent_at: 1 },
  { id: 'm2', kind: 'fact', text: 'নাম হৃদয়', created_at: 2, provenance: 'user_explicit', consent_at: 2 },
  { id: 'm3', kind: 'preference', text: 'সংক্ষিপ্ত উত্তর পছন্দ', created_at: 3, provenance: 'user_explicit', consent_at: 3 },
]

function stub(items: MemoryItem[] | null, ok = true): Transport {
  return {
    kind: 'mock',
    async call() {
      if (!ok) return { v: 7, id: 'x', ok: false, error: { code: 'E_TOOL_FAILED' } } as never
      return { v: 7, id: 'm', ok: true, result: { items: items ?? [] } } as never
    },
  }
}

describe('synapse memory graph', () => {
  it('draws real memories and computes the stat row from them', async () => {
    render(<MemoryGraph transport={stub(ITEMS)} />)
    await waitFor(() => expect(screen.getByText('SYNAPSES')).toBeTruthy())
    const stats = screen.getByText('SYNAPSES').parentElement as HTMLElement
    expect(within(stats).getByText('3')).toBeTruthy()
    expect(within(stats).getAllByText('2')).toHaveLength(2) // 2 neurons + 2 facts
    expect(screen.getByRole('img', { name: '3 টি মেমোরির সিন্যাপস মানচিত্র' })).toBeTruthy()
    expect(screen.getByText(/দোকান/)).toBeTruthy()
  })

  it('shows an honest empty state and never fabricates links', async () => {
    render(<MemoryGraph transport={stub([])} />)
    await waitFor(() => expect(screen.getByText(/এখনো কোনো মেমোরি নেই/)).toBeTruthy())
    expect(screen.queryByRole('img')).toBeNull()
  })

  it('reports load failure instead of an empty-but-green graph', async () => {
    render(<MemoryGraph transport={stub(null, false)} />)
    expect(await screen.findByRole('alert')).toBeTruthy()
  })

  it('layout is deterministic and bounded to the canvas', () => {
    const a = graphLayout(ITEMS)
    const b = graphLayout(ITEMS)
    expect(a.nodes.map((n) => [n.x, n.y])).toEqual(b.nodes.map((n) => [n.x, n.y]))
    for (const node of a.nodes) {
      expect(node.x).toBeGreaterThanOrEqual(0)
      expect(node.x).toBeLessThanOrEqual(640)
      expect(node.y).toBeGreaterThanOrEqual(0)
      expect(node.y).toBeLessThanOrEqual(380)
    }
    // every memory has a spoke to the core
    expect(a.edges.filter((e) => e.to === -1).length).toBe(ITEMS.length)
  })
})
