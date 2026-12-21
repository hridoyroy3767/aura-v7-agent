import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import OfficeDashboard from './OfficeDashboard'
import { DEFAULT_CHARACTER } from '../../lib/characters'
import type { MemoryItem, Transport } from '../../lib/ipc'

afterEach(() => localStorage.clear())

function stubTransport(items: MemoryItem[]): Transport {
  return {
    kind: 'mock',
    async call(op) {
      if (op === 'MemoryManage') return { v: 7, id: 'm', ok: true, result: { items } } as never
      if (op === 'HealthProbe') return {
        v: 7, id: 'h', ok: true,
        result: { alive: true, status: 'ready', checks: { store: true, policy: true, providers_configured: 1 } },
      } as never
      return { v: 7, id: 'x', ok: true, result: {} } as never
    },
  }
}

const ITEMS: MemoryItem[] = [
  { id: 'm1', kind: 'fact', text: 'দোকান সাতক্ষীরায়', created_at: 1, provenance: 'user_explicit', consent_at: 1 },
  { id: 'm2', kind: 'fact', text: 'নাম হৃদয়', created_at: 2, provenance: 'user_explicit', consent_at: 2 },
  { id: 'm3', kind: 'preference', text: 'সংক্ষিপ্ত উত্তর', created_at: 3, provenance: 'user_explicit', consent_at: 3 },
]

describe('AURA OFFICE dashboard', () => {
  it('shows memory stats, persona and wake word, and routes room clicks', async () => {
    const onNavigate = vi.fn()
    render(
      <OfficeDashboard transport={stubTransport(ITEMS)} offline={false} safeMode={false}
        character={DEFAULT_CHARACTER} bossName="হৃদয়" agentName="AURA" wakeWord="hey aura"
        onNavigate={onNavigate} />,
    )
    expect(screen.getByRole('heading', { name: /ভালো হোক, হৃদয়/ })).toBeTruthy()
    expect(await screen.findByText('৩ টি')).toBeTruthy()
    expect(screen.getByText('তথ্য ২ · সিন্যাপস ৩')).toBeTruthy()
    expect(screen.getByText('AURA-Breezy')).toBeTruthy()
    expect(screen.getByText('“hey aura”')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: /মেমোরি কোর/ }))
    expect(onNavigate).toHaveBeenCalledWith('memory')
    fireEvent.click(screen.getByRole('button', { name: /বিজনেস কাউন্টার/ }))
    expect(onNavigate).toHaveBeenCalledWith('business')
  })

  it('never fakes a green memory count when the load fails', async () => {
    const transport: Transport = {
      kind: 'mock',
      async call() { return { v: 7, id: 'x', ok: false, error: { code: 'E_TOOL_FAILED' } } as never },
    }
    render(
      <OfficeDashboard transport={transport} offline safeMode
        character={DEFAULT_CHARACTER} bossName="" agentName="AURA" wakeWord="hey aura"
        onNavigate={vi.fn()} />,
    )
    await waitFor(() => expect(screen.getAllByText('লোড ব্যর্থ').length).toBeGreaterThan(0))
    expect(screen.getByText('SAFE MODE')).toBeTruthy()
  })
})
