import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import Dashboard from './Dashboard'
import type { MemoryItem, Transport } from '../../lib/ipc'

interface StubOpts {
  probeOk?: boolean
  memoryOk?: boolean
  providers?: number
}

function dashStub(opts: StubOpts = {}): { transport: Transport; counts: { HealthProbe: number; MemoryManage: number } } {
  const { probeOk = true, memoryOk = true, providers = 1 } = opts
  const counts = { HealthProbe: 0, MemoryManage: 0 }
  const items: MemoryItem[] = [
    { id: 'm1', kind: 'fact', text: 'অফিস ঢাকায়', created_at: 1, provenance: 'user_explicit', consent_at: 1 },
    { id: 'm2', kind: 'fact', text: 'নাম রহিম', created_at: 2, provenance: 'user_explicit', consent_at: 2 },
    { id: 'm3', kind: 'preference', text: 'ছোট উত্তর', created_at: 3, provenance: 'user_explicit', consent_at: 3 },
  ]
  const transport: Transport = {
    kind: 'mock',
    async call(op, payload) {
      if (op === 'HealthProbe') {
        counts.HealthProbe += 1
        if (!probeOk) return { v: 7, id: 't', ok: false, error: { code: 'E_RUNTIME_DOWN' } } as never
        return {
          v: 7, id: 't', ok: true,
          result: {
            alive: true, status: 'ready',
            checks: { store: true, policy: true, providers_configured: providers, fts: true },
          },
        } as never
      }
      if (op === 'MemoryManage') {
        counts.MemoryManage += 1
        if (!memoryOk) return { v: 7, id: 't', ok: false, error: { code: 'E_TOOL_FAILED' } } as never
        return { v: 7, id: 't', ok: true, result: { items } } as never
      }
      return { v: 7, id: 't', ok: false, error: { code: 'E_SCHEMA_INVALID' } } as never
    },
  }
  return { transport, counts }
}

describe('Dashboard', () => {
  it('shows runtime state, provider count, memory total and the kind breakdown', async () => {
    const { transport } = dashStub()
    render(<Dashboard transport={transport} />)
    // Wait for the probe's verdict, not just the tile: the state element exists
    // from the very first (loading) render, so element-existence waits race the
    // probe and were flaky under CI load.
    await screen.findByText('প্রস্তুত')
    expect(screen.getByTestId('runtime-state').textContent).toContain('প্রস্তুত')
    expect(screen.getByTestId('memory-total').textContent).toContain('৩টি')
    expect(screen.getByText('১টি চালু')).toBeTruthy()
    // legend: two facts, one preference
    expect(screen.getByText('তথ্য')).toBeTruthy()
    expect(screen.getByText('পছন্দ')).toBeTruthy()
    // checks list is populated from the probe, not guessed
    expect(screen.getAllByText('সচল').length).toBeGreaterThanOrEqual(3)
    expect(screen.getByText(/সর্বশেষ/)).toBeTruthy()
  })

  it('re-probes on refresh', async () => {
    const { transport, counts } = dashStub()
    render(<Dashboard transport={transport} />)
    // The refresh label only appears once the initial probe has settled —
    // waiting for it (instead of the always-present state tile) removes the
    // race that made this test flaky on loaded CI machines.
    await screen.findByRole('button', { name: /হালনাগাদ/ })
    const before = counts.HealthProbe
    fireEvent.click(screen.getByRole('button', { name: /হালনাগাদ/ }))
    await waitFor(() => expect(counts.HealthProbe).toBeGreaterThan(before))
    await waitFor(() => expect((screen.getByRole('button', { name: /হালনাগাদ/ }) as HTMLButtonElement).disabled).toBe(false))
  })

  it('a failed probe shows the runtime as down with a loud alert — never a green lie', async () => {
    const { transport } = dashStub({ probeOk: false })
    render(<Dashboard transport={transport} />)
    // The alert only exists after the failed probe lands; wait for it first.
    await screen.findByRole('alert')
    expect(screen.getByTestId('runtime-state').textContent).toContain('নেই')
    // memory still loads: one failure must not blank the other tile
    expect(screen.getByTestId('memory-total').textContent).toContain('৩টি')
  })

  it('a failed memory load says so instead of showing zero', async () => {
    const { transport } = dashStub({ memoryOk: false })
    render(<Dashboard transport={transport} />)
    // Wait for the failure verdict itself — the total tile exists (with a
    // placeholder) before the probe settles.
    await screen.findByText('লোড ব্যর্থ')
    const total = screen.getByTestId('memory-total')
    expect(total.textContent).toContain('লোড ব্যর্থ')
    expect(total.textContent).not.toContain('০টি')
    expect(screen.getByText(/আনা যায়নি/)).toBeTruthy()
  })

  it('labels the mock preview honestly', async () => {
    const { transport } = dashStub()
    render(<Dashboard transport={transport} offline />)
    expect(await screen.findByText('MOCK')).toBeTruthy()
  })

  it('zero providers reads as a warning, not a success', async () => {
    const { transport } = dashStub({ providers: 0 })
    render(<Dashboard transport={transport} />)
    expect(await screen.findByText('কনফিগার নেই')).toBeTruthy()
    expect(screen.getByText('পরিকল্পনা তৈরি হবে না')).toBeTruthy()
  })
})
