import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

const { tauriTransportMock, runtimeTransportMock, invokeMock, isTauriMock } = vi.hoisted(() => ({
  tauriTransportMock: vi.fn(), runtimeTransportMock: vi.fn(), invokeMock: vi.fn(), isTauriMock: vi.fn(),
}))
vi.mock('./lib/ipc', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./lib/ipc')>()),
  tauriTransport: tauriTransportMock,
  createMock: vi.fn(() => null),
}))
vi.mock('./lib/runtime', () => ({ isDev: () => true, runtimeTransport: runtimeTransportMock }))
vi.mock('@tauri-apps/api/core', () => ({ invoke: invokeMock, isTauri: isTauriMock }))
import App from './App'

const transport = {
  kind: 'tauri' as const,
  async call(op: string) {
    if (op === 'HealthProbe') return { v: 7, id: 'health', op, ok: true, result: {
      alive: true, status: 'ready', checks: { store: true, policy: true, providers_configured: 1 },
    } }
    if (op === 'MemoryManage') return { v: 7, id: 'memory', op, ok: true, result: { items: [] } }
    return { v: 7, id: 'other', op, ok: true, result: {} }
  },
}

beforeEach(() => {
  window.localStorage.setItem('aura.onboarding.v1', 'done')
})

afterEach(() => {
  tauriTransportMock.mockReset()
  runtimeTransportMock.mockReset()
  invokeMock.mockReset()
  isTauriMock.mockReset()
  localStorage.clear()
})

describe('AURA v8 Maya-style workspace shell', () => {
  it('boots into the office dashboard with the chat rail and navigates to settings', async () => {
    tauriTransportMock.mockReturnValue(transport)
    runtimeTransportMock.mockResolvedValue(null)
    isTauriMock.mockReturnValue(false)
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'তোমার অফিস', level: 1 })).toBeTruthy()
    // office board + chat rail both live on home
    expect(screen.getByText('AURA OFFICE · AURA')).toBeTruthy()
    expect(screen.getByPlaceholderText('AURA-কে লিখো…')).toBeTruthy()
    expect(screen.getByText(/AURA তোমার ব্যক্তিগত সহকারী/)).toBeTruthy()
    expect(screen.getByLabelText('AURA voice and chat panel').hasAttribute('hidden')).toBe(false)
    expect(screen.getByText('MANUAL CONTEXT')).toBeTruthy()

    // live voice one click away, back again
    fireEvent.click(screen.getByRole('button', { name: 'লাইভ ভয়েস ↗' }))
    expect(await screen.findByRole('heading', { name: 'লাইভ ভয়েস', hidden: true })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '← চ্যাট' }))
    expect(screen.getByPlaceholderText('AURA-কে লিখো…')).toBeTruthy()

    const nav = screen.getByRole('navigation', { name: 'প্রধান নেভিগেশন' })
    fireEvent.click(within(nav).getByRole('button', { name: /সেটিংস/ }))
    expect(await screen.findByRole('heading', { name: 'সেটিংস', level: 2 })).toBeTruthy()
    expect(screen.getByText(/browser preview-তে secret input গ্রহণ বা সংরক্ষণ করা হয় না/)).toBeTruthy()
    // nine settings tabs exactly like Maya
    const tabs = screen.getByRole('tablist', { name: 'সেটিংস বিভাগ' })
    for (const label of ['রূপ', 'সাধারণ', 'সচেতনতা', 'গ্রাফিক্স', 'অ্যাকাউন্ট', 'ভয়েস', 'এআই', 'টুল', 'উন্নত']) {
      expect(within(tabs).getByRole('tab', { name: new RegExp(label) })).toBeTruthy()
    }
    expect(screen.getByLabelText('AURA companion').getAttribute('data-presence')).toBe('idle')
  })

  it('runs the cinematic onboarding on first boot and skips cleanly', async () => {
    window.localStorage.removeItem('aura.onboarding.v1')
    tauriTransportMock.mockReturnValue(transport)
    runtimeTransportMock.mockResolvedValue(null)
    isTauriMock.mockReturnValue(false)
    render(<App />)
    expect(await screen.findByRole('dialog', { name: 'AURA প্রথমবার চালুর সেটআপ' })).toBeTruthy()
    expect(screen.getByText('AURA জেগে উঠছে…')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'সেটআপ পরে করব' }))
    expect(window.localStorage.getItem('aura.onboarding.v1')).toBe('done')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(await screen.findByRole('heading', { name: 'তোমার অফিস', level: 1 })).toBeTruthy()
  })

  it('routes the new module views from the side nav', async () => {
    tauriTransportMock.mockReturnValue(transport)
    runtimeTransportMock.mockResolvedValue(null)
    isTauriMock.mockReturnValue(false)
    render(<App />)
    await screen.findByRole('heading', { name: 'তোমার অফিস', level: 1 })
    const nav = screen.getByRole('navigation', { name: 'প্রধান নেভিগেশন' })

    fireEvent.click(within(nav).getByRole('button', { name: /বিজনেস/ }))
    expect(await screen.findByRole('heading', { name: 'বিজনেস কাউন্টার', level: 2 })).toBeTruthy()

    fireEvent.click(within(nav).getByRole('button', { name: /প্লাগইন/ }))
    expect(await screen.findByRole('heading', { name: 'প্লাগইন গ্যারেজ', level: 2 })).toBeTruthy()

    fireEvent.click(within(nav).getByRole('button', { name: /এজেন্ট চ্যাট/ }))
    expect(await screen.findByRole('heading', { name: 'এজেন্ট চ্যাট', level: 1 })).toBeTruthy()
    expect(screen.getByRole('tab', { name: /ওয়ার্কার/ })).toBeTruthy()
  })
})
