import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

const { invokeMock, isTauriMock } = vi.hoisted(() => ({ invokeMock: vi.fn(), isTauriMock: vi.fn() }))
vi.mock('@tauri-apps/api/core', () => ({ invoke: invokeMock, isTauri: isTauriMock }))
import VoicePanel from './VoicePanel'
import type { Transport } from '../../lib/ipc'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  invokeMock.mockReset()
  isTauriMock.mockReset()
})

describe('packaged Tauri voice credential flow', () => {
  it('stores the key through native command and mints a one-use token only after consent and Start', async () => {
    vi.stubEnv('DEV', false)
    isTauriMock.mockReturnValue(true)
    invokeMock.mockImplementation(async (command: string) => {
      if (command === 'voice_key_status') return false
      if (command === 'save_gemini_api_key' || command === 'remove_gemini_api_key') return undefined
      if (command === 'create_gemini_live_token') return {
        token: 'auth_tokens/opaque-short-lived-token-1234',
        model: 'gemini-3.8-live',
        websocketUrl: 'wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContentConstrained',
        setup: { model: 'models/gemini-3.8-live', tools: [] },
      }
      throw new Error('unexpected native command')
    })

    render(<VoicePanel transport={{ kind: 'mock', async call() { return { v: 7, id: 'test', ok: true } as never } } as Transport} />)
    await screen.findByText(/Gemini API key দিতে হবে/)
    const keyField = screen.getByLabelText('Gemini API key') as HTMLInputElement
    expect(keyField.type).toBe('password')
    fireEvent.change(keyField, { target: { value: 'fake-gemini-test-key-0123456789' } })
    fireEvent.click(screen.getByRole('button', { name: 'OS-এ সুরক্ষিতভাবে সংরক্ষণ' }))
    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith('save_gemini_api_key', {
      apiKey: 'fake-gemini-test-key-0123456789',
    }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'কথা শুরু করুন' }).hasAttribute('disabled')).toBe(true))
    expect(invokeMock).not.toHaveBeenCalledWith('create_gemini_live_token')

    fireEvent.click(screen.getByRole('checkbox'))
    const start = screen.getByRole('button', { name: 'কথা শুরু করুন' }) as HTMLButtonElement
    await waitFor(() => expect(start.disabled).toBe(false))
    fireEvent.click(start)
    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith('create_gemini_live_token'))
  })
})
