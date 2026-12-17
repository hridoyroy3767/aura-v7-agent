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
import VoicePanel from './VoicePanel'
import type { Transport } from '../../lib/ipc'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  invokeMock.mockReset()
  isTauriMock.mockReset()
  listenMock.mockReset()
  listeners.clear()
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

  it('keeps PTT sessions muted by default and unmutes only while the native shortcut is held', async () => {
    class FakeWebSocket {
      static latest: FakeWebSocket | null = null
      static readonly OPEN = 1
      static readonly CLOSING = 2
      readyState = 0
      send = vi.fn()
      onopen: ((event: Event) => void) | null = null
      onmessage: ((event: MessageEvent) => void) | null = null
      onerror: ((event: Event) => void) | null = null
      onclose: ((event: CloseEvent) => void) | null = null
      constructor() { FakeWebSocket.latest = this }
      close() { this.readyState = 3 }
      open() { this.readyState = FakeWebSocket.OPEN; this.onopen?.(new Event('open')) }
    }
    vi.stubEnv('DEV', false)
    vi.stubGlobal('WebSocket', FakeWebSocket)
    const track = { enabled: true, stop: vi.fn() }
    vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: vi.fn(async () => ({
      getTracks: () => [track], getAudioTracks: () => [track],
    })) } })
    class FakeAudioContext {
      state = 'running'
      sampleRate = 48_000
      currentTime = 0
      destination = {}
      resume = vi.fn(async () => {})
      close = vi.fn(async () => {})
      createMediaStreamSource = vi.fn(() => ({ connect: vi.fn(), disconnect: vi.fn() }))
      createScriptProcessor = vi.fn(() => ({ connect: vi.fn(), disconnect: vi.fn(), onaudioprocess: null }))
      createGain = vi.fn(() => ({ gain: { value: 1 }, connect: vi.fn(), disconnect: vi.fn() }))
    }
    vi.stubGlobal('AudioContext', FakeAudioContext)
    isTauriMock.mockReturnValue(true)
    invokeMock.mockImplementation(async (command: string) => {
      if (command === 'voice_key_status') return true
      if (command === 'create_gemini_live_token') return {
        token: 'auth_tokens/opaque-short-lived-token-1234',
        model: 'gemini-3.8-live',
        websocketUrl: 'wss://generativelanguage.googleapis.com/ws/live',
        setup: { model: 'models/gemini-3.8-live', tools: [] },
      }
      return undefined
    })
    listenMock.mockImplementation(async (event: string, handler: (value: { payload: boolean }) => void) => {
      listeners.set(event, handler)
      return vi.fn()
    })

    render(<VoicePanel
      transport={{ kind: 'mock', async call() { return { v: 7, id: 'test', ok: true } as never } }}
      pttShortcut="Alt+Shift+Space"
    />)
    await waitFor(() => expect(listeners.has('aura-ptt')).toBe(true))
    fireEvent.click(screen.getByRole('checkbox'))
    const start = screen.getByRole('button', { name: 'কথা শুরু করুন' }) as HTMLButtonElement
    await waitFor(() => expect(start.disabled).toBe(false))
    fireEvent.click(start)
    await waitFor(() => expect(FakeWebSocket.latest).not.toBeNull())
    const socket = FakeWebSocket.latest!
    socket.open()
    await act(async () => { socket.onmessage?.({ data: JSON.stringify({ setupComplete: {} }) } as MessageEvent) })
    await waitFor(() => expect(track.enabled).toBe(false))

    await act(async () => { listeners.get('aura-ptt')?.({ payload: true }) })
    await waitFor(() => expect(track.enabled).toBe(true))
    await act(async () => { listeners.get('aura-ptt')?.({ payload: false }) })
    await waitFor(() => expect(track.enabled).toBe(false))
  })
})
