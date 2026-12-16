import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { decodeLiveEvent, useLiveVoice } from './use-live-voice'

class FakeWebSocket {
  static latest: FakeWebSocket | null = null
  static readonly OPEN = 1
  static readonly CLOSING = 2
  readyState = 0
  send = vi.fn<(data: string) => void>()
  onopen: ((event: Event) => void) | null = null
  onmessage: ((event: MessageEvent) => void) | null = null
  onerror: ((event: Event) => void) | null = null
  onclose: ((event: CloseEvent) => void) | null = null
  constructor(readonly url: string) { FakeWebSocket.latest = this }
  close(code = 1000, reason = '') {
    this.readyState = 3
    this.onclose?.({ code, reason } as CloseEvent)
  }
  open() {
    this.readyState = FakeWebSocket.OPEN
    this.onopen?.(new Event('open'))
  }
}

function VoiceHarness() {
  const voice = useLiveVoice()
  return <>
    <button onClick={() => voice.start({
      url: 'wss://generativelanguage.googleapis.com/ws/live?access_token=auth_tokens%2Fshort-lived-test-token',
      direct: true,
      setup: { model: 'models/gemini-3.8-live', generationConfig: { responseModalities: ['AUDIO'] }, tools: [] },
    })}>Connect native session</button>
    <span role="status">{voice.status}</span>
  </>
}

afterEach(() => {
  vi.unstubAllGlobals()
  FakeWebSocket.latest = null
})

describe('Gemini Live response decoding', () => {
  it('parses a JSON text frame', async () => {
    await expect(decodeLiveEvent('{"setupComplete":{}}')).resolves.toEqual({ setupComplete: {} })
  })

  it('parses a JSON Blob frame', async () => {
    const event = { serverContent: { modelTurn: { parts: [] } } }
    await expect(decodeLiveEvent(new Blob([JSON.stringify(event)]))).resolves.toEqual(event)
  })

  it('parses a JSON ArrayBuffer frame', async () => {
    const bytes = new TextEncoder().encode('{"setupComplete":{}}')
    await expect(decodeLiveEvent(bytes.buffer)).resolves.toEqual({ setupComplete: {} })
  })
})

describe('Tauri direct Gemini Live handshake', () => {
  it('sends the locked setup as the first WebSocket message after opening', async () => {
    vi.stubGlobal('WebSocket', FakeWebSocket)
    vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: vi.fn(async () => ({ getTracks: () => [{ stop: vi.fn() }] })) } })
    class FakeAudioContext {
      state = 'running'
      sampleRate = 48_000
      currentTime = 0
      destination = {}
      resume = vi.fn(async () => {})
      close = vi.fn(async () => {})
    }
    vi.stubGlobal('AudioContext', FakeAudioContext)

    const view = render(<VoiceHarness />)
    fireEvent.click(screen.getByRole('button', { name: 'Connect native session' }))
    await waitFor(() => expect(FakeWebSocket.latest).not.toBeNull())
    const socket = FakeWebSocket.latest!
    expect(socket.url).toContain('access_token=auth_tokens%2Fshort-lived-test-token')
    expect(socket.send).not.toHaveBeenCalled()

    socket.open()
    await waitFor(() => expect(socket.send).toHaveBeenCalledTimes(1))
    const firstMessage = JSON.parse(socket.send.mock.calls[0]![0]!) as { setup: Record<string, unknown> }
    expect(firstMessage.setup).toMatchObject({
      model: 'models/gemini-3.8-live',
      generationConfig: { responseModalities: ['AUDIO'] },
      tools: [],
    })
    expect(screen.getByRole('status').textContent).toBe('connecting')
    view.unmount()
  })
})
