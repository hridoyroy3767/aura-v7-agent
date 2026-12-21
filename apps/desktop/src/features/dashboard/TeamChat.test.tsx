import { afterEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import TeamChat from './TeamChat'
import type { Transport } from '../../lib/ipc'

afterEach(() => localStorage.clear())

const transport: Transport = {
  kind: 'mock',
  async call(op) {
    if (op === 'HealthProbe') return {
      v: 7, id: 'h', ok: true,
      result: { alive: true, checks: { store: true, policy: false } },
    } as never
    return { v: 7, id: 'x', ok: true, result: {} } as never
  },
}

describe('team console tabs', () => {
  it('keeps the agent chat as the main surface and shows honest worker/roster info', async () => {
    render(<TeamChat transport={transport} main={<div>মূল চ্যাট সারফেস</div>} />)
    expect(screen.getByText('মূল চ্যাট সারফেস')).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: /অ্যাক্টিভিটি/ }))
    expect(await screen.findByText('রানটাইম: সংযুক্ত ও সচল')).toBeTruthy()
    expect(screen.getByText('store: true')).toBeTruthy()
    expect(screen.getByText('policy: false')).toBeTruthy()
    // no fabricated activity items
    expect(screen.queryByText(/কৃত্রিম কাজ/)).toBeNull()

    fireEvent.click(screen.getByRole('tab', { name: /ওয়ার্কার/ }))
    expect(screen.getByText('BROWSER WORKER')).toBeTruthy()
    expect(screen.getByText('SYSTEM WORKER')).toBeTruthy()
    expect(screen.getByText(/একই policy-gated runtime/)).toBeTruthy()
    fireEvent.click(screen.getByRole('tab', { name: /এজেন্ট চ্যাট/ }))
    expect(screen.getByText('মূল চ্যাট সারফেস')).toBeTruthy()
  })

  it('reports a disconnected runtime instead of inventing activity', async () => {
    const down: Transport = { kind: 'mock', async call() { return { v: 7, id: 'x', ok: false, error: { code: 'E_RUNTIME_DOWN' } } as never } }
    render(<TeamChat transport={down} main={<div>chat</div>} />)
    fireEvent.click(screen.getByRole('tab', { name: /অ্যাক্টিভিটি/ }))
    expect(await screen.findByText('রানটাইম: সংযুক্ত নয়')).toBeTruthy()
  })
})
