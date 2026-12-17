import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'

const { invokeMock, isTauriMock, listenMock, listeners } = vi.hoisted(() => ({
  invokeMock: vi.fn(),
  isTauriMock: vi.fn(),
  listenMock: vi.fn(),
  listeners: new Map<string, (event: { payload: boolean }) => void>(),
}))
vi.mock('@tauri-apps/api/core', () => ({ invoke: invokeMock, isTauri: isTauriMock }))
vi.mock('@tauri-apps/api/event', () => ({ listen: listenMock }))
import CompanionOverlay from './CompanionOverlay'

afterEach(() => {
  invokeMock.mockReset()
  isTauriMock.mockReset()
  listenMock.mockReset()
  listeners.clear()
  delete document.documentElement.dataset.auraOverlay
})

describe('floating AURA companion overlay', () => {
  it('reflects native push-to-talk state and only offers a hide action when persistent mode is enabled', async () => {
    isTauriMock.mockReturnValue(true)
    invokeMock.mockImplementation(async (command: string) => {
      if (command === 'ptt_shortcut_status') return 'Alt+Shift+Space'
      if (command === 'companion_overlay_status') return true
      return undefined
    })
    listenMock.mockImplementation(async (event: string, handler: (value: { payload: boolean }) => void) => {
      listeners.set(event, handler)
      return vi.fn()
    })

    render(<CompanionOverlay />)
    expect(await screen.findByText('HOLD YOUR SHORTCUT TO TALK')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Hide desktop companion' })).toBeTruthy()

    act(() => listeners.get('aura-ptt')?.({ payload: true }))
    expect(screen.getByText('PUSH TO TALK · ACTIVE')).toBeTruthy()
    expect(screen.getByLabelText('AURA desktop companion').getAttribute('data-ptt')).toBe('pressed')

    fireEvent.click(screen.getByRole('button', { name: 'Hide desktop companion' }))
    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith('set_companion_overlay', { enabled: false }))
  })
})
