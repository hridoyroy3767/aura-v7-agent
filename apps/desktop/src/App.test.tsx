import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

const { tauriTransportMock, runtimeTransportMock, invokeMock, isTauriMock } = vi.hoisted(() => ({
  tauriTransportMock: vi.fn(), runtimeTransportMock: vi.fn(), invokeMock: vi.fn(), isTauriMock: vi.fn(),
}))
vi.mock('./lib/ipc', () => ({ tauriTransport: tauriTransportMock, createMock: vi.fn(() => null) }))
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

afterEach(() => {
  tauriTransportMock.mockReset()
  runtimeTransportMock.mockReset()
  invokeMock.mockReset()
  isTauriMock.mockReset()
  localStorage.clear()
})

describe('AURA workspace shell', () => {
  it('opens on overview and navigates to the provider settings without losing the app shell', async () => {
    tauriTransportMock.mockReturnValue(transport)
    runtimeTransportMock.mockResolvedValue(null)
    isTauriMock.mockReturnValue(false)
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'তোমার কাজের জায়গা' })).toBeTruthy()
    // The side rail opens on the chat box, exactly like the reference layout.
    expect(screen.getByPlaceholderText('AURA-কে লিখো…')).toBeTruthy()
    expect(screen.getByText(/AURA\ তোমার\ ব্যক্তিগত\ সহকারী/)).toBeTruthy()
    expect(screen.getByLabelText('AURA voice and chat panel').hasAttribute('hidden')).toBe(false)
    expect(screen.getByText('MANUAL CONTEXT')).toBeTruthy()

    // Live voice stays one click away, and comes back to the chat the same way.
    fireEvent.click(screen.getByRole('button', { name: 'লাইভ ভয়েস ↗' }))
    expect(await screen.findByRole('heading', { name: 'লাইভ ভয়েস', hidden: true })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '← চ্যাট' }))
    expect(screen.getByPlaceholderText('AURA-কে লিখো…')).toBeTruthy()

    const nav = screen.getByRole('navigation', { name: 'দ্রুত নেভিগেশন' })
    fireEvent.click(within(nav).getByRole('button', { name: /SETTINGS/ }))
    expect(await screen.findByRole('heading', { name: 'সেটিংস', level: 2 })).toBeTruthy()
    expect(screen.getByText(/browser preview-তে secret input গ্রহণ বা সংরক্ষণ করা হয় না/)).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'AURA' })).toBeTruthy()
    expect(screen.getByLabelText('AURA companion').getAttribute('data-presence')).toBe('idle')
  })

  it('makes the screenshot-inspired capability gaps explicit rather than advertising them as live', async () => {
    tauriTransportMock.mockReturnValue(transport)
    runtimeTransportMock.mockResolvedValue(null)
    isTauriMock.mockReturnValue(false)
    render(<App />)
    await screen.findByRole('heading', { name: 'তোমার কাজের জায়গা' })
    const nav = screen.getByRole('navigation', { name: 'দ্রুত নেভিগেশন' })
    fireEvent.click(within(nav).getByRole('button', { name: /SKILLS/ }))
    expect(await screen.findByRole('heading', { name: 'দক্ষতা ও ক্ষমতা', level: 2 })).toBeTruthy()
    expect(screen.getByText('Persistent animated character')).toBeTruthy()
    expect(screen.getByText('Global push-to-talk + overlay')).toBeTruthy()
    expect(screen.getByText('Daily web brief')).toBeTruthy()
    expect(screen.getByText('Phone remote')).toBeTruthy()
    expect(screen.getAllByText('সেটআপ দরকার').length).toBe(2)
    expect(screen.getAllByText('এখনো নেই').length).toBe(2)
  })
})
