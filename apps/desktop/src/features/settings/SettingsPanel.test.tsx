import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

const { invokeMock, isTauriMock } = vi.hoisted(() => ({ invokeMock: vi.fn(), isTauriMock: vi.fn() }))
vi.mock('@tauri-apps/api/core', () => ({ invoke: invokeMock, isTauri: isTauriMock }))
import SettingsPanel from './SettingsPanel'

afterEach(() => {
  invokeMock.mockReset()
  isTauriMock.mockReset()
  localStorage.clear()
})

describe('provider Settings', () => {
  it('never accepts a provider secret in browser preview', () => {
    isTauriMock.mockReturnValue(false)
    render(<SettingsPanel />)
    expect(screen.getByText(/browser preview/)).toBeTruthy()
    expect((screen.getByLabelText('Google Gemini API key') as HTMLInputElement).disabled).toBe(true)
    expect((screen.getByLabelText('xAI Grok API key') as HTMLInputElement).disabled).toBe(true)
    expect(invokeMock).not.toHaveBeenCalled()
  })

  it('checks only boolean status, stores a key natively, clears the draft, and never displays it back', async () => {
    isTauriMock.mockReturnValue(true)
    invokeMock.mockImplementation(async (command: string, args?: { provider?: string }) => {
      if (command === 'provider_key_status') return args?.provider === 'gemini'
      if (command === 'save_provider_api_key') return undefined
      return undefined
    })
    render(<SettingsPanel />)
    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith('provider_key_status', { provider: 'grok' }))

    const input = screen.getByLabelText('Google Gemini API key') as HTMLInputElement
    const draft = 'k'.repeat(24)
    fireEvent.change(input, { target: { value: draft } })
    fireEvent.click(screen.getByRole('button', { name: 'Key বদলান' }))

    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith('save_provider_api_key', { provider: 'gemini', apiKey: draft }))
    await waitFor(() => expect(input.value).toBe(''))
    expect(screen.queryByText(draft)).toBeNull()
    expect(await screen.findByText(/key OS credential store-এ রাখা হয়েছে/)).toBeTruthy()
    expect(screen.getByText(/AURA বন্ধ করে আবার চালু করুন/)).toBeTruthy()
  })

  it('removes a configured provider credential without asking for or returning its value', async () => {
    isTauriMock.mockReturnValue(true)
    invokeMock.mockImplementation(async (command: string) => {
      if (command === 'provider_key_status') return true
      return undefined
    })
    render(<SettingsPanel />)
    const remove = await screen.findAllByRole('button', { name: 'Key সরান' })
    expect(remove).toHaveLength(2)
    fireEvent.click(remove[1]!)
    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith('remove_provider_api_key', { provider: 'grok' }))
    expect(await screen.findByText(/xAI Grok key OS credential store থেকে সরানো হয়েছে/)).toBeTruthy()
  })
})
