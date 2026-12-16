import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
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

type ObservedEvent = { type: string; reason?: string; error?: { message?: string } }
let observed: ObservedEvent[] = []

function VoiceHarness() {
  const voice = useLiveVoice({ onEvent: (event) => { observed.push(event) } })
  return <>
    <button onClick={() => voice.start({
      url: 'wss://generativelanguage.googleapis.com/ws/live?access_token=auth_tokens%2Fshort-lived-test-token',
      direct: true,
      setup: { model: 'models/gemini-3.8-live', generationConfig: { responseModalities: ['AUDIO'] }, tools: [] },
    })}>Connect native session</button>
    <span role="status">{voice.status}</span>
    <span role="alert">{voice.error ?? ''}</span>
  </>
}

afterEach(() => {
  vi.unstubAllGlobals()
  FakeWebSocket.latest = null
  observed = []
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

  it('parses a JSON typed-array view frame', async () => {
    const bytes = new TextEncoder().encode('{"setupComplete":{}}')
    await expect(decodeLiveEvent(new Uint8Array(bytes.buffer, 0, bytes.byteLength)))
      .resolves.toEqual({ setupComplete: {} })
  })

  it('reports invalid JSON without echoing the payload', async () => {
    const payload = 'NOT-JSON SECRET-AUDIO-BYTES-9984'
    const error = await decodeLiveEvent(payload).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(TypeError)
    expect((error as Error).message).toBe('Gemini Live response was not valid JSON')
    expect((error as Error).message).not.toContain('SECRET-AUDIO-BYTES')
  })

  it('rejects a JSON array with a shape error', async () => {
    await expect(decodeLiveEvent('[]')).rejects.toThrow('Gemini Live response was not a JSON object')
  })

  it('names the frame type for unsupported input', async () => {
    await expect(decodeLiveEvent(42)).rejects.toThrow('unsupported Gemini Live message type: number')
    await expect(decodeLiveEvent(null)).rejects.toThrow('unsupported Gemini Live message type: null')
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

async function connectNativeSession() {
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
  socket.open()
  await waitFor(() => expect(socket.send).toHaveBeenCalled())
  return { view, socket }
}

describe('Gemini Live error isolation', () => {
  it('closes with a framed decode error and never echoes the payload', async () => {
    const { view, socket } = await connectNativeSession()
    await act(async () => { socket.onmessage?.({ data: 'GARBAGE-SECRET-7788' } as MessageEvent) })
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('could not be decoded'))
    const alert = screen.getByRole('alert').textContent ?? ''
    expect(alert).toContain('string')
    expect(alert).toContain('not valid JSON')
    expect(alert).not.toContain('GARBAGE-SECRET-7788')
    expect(observed.find((event) => event.type === 'app.error')?.reason).toBe('response-decode')
    await waitFor(() => expect(screen.getByRole('status').textContent).toBe('closed'))
    view.unmount()
  })

  it('labels a server rejection as its own category', async () => {
    const { view, socket } = await connectNativeSession()
    await act(async () => { socket.onmessage?.({ data: JSON.stringify({ error: { code: 400, message: 'nope' } }) } as MessageEvent) })
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('rejected the session setup or input'))
    expect(observed.find((event) => event.type === 'app.error')?.reason).toBe('server-rejected')
    view.unmount()
  })

  it('labels a relay app.error frame as relay, not as a decode failure', async () => {
    const { view, socket } = await connectNativeSession()
    await act(async () => { socket.onmessage?.({ data: JSON.stringify({ type: 'app.error', error: { message: 'Gemini voice response was too large' } }) } as MessageEvent) })
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Gemini voice response was too large'))
    expect(observed.find((event) => event.type === 'app.error')?.reason).toBe('relay')
    view.unmount()
  })

  it('labels a microphone startup failure as startup', async () => {
    vi.stubGlobal('WebSocket', FakeWebSocket)
    vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: vi.fn(async () => { throw new Error('Permission denied') }) } })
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
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Permission denied'))
    expect(observed.find((event) => event.type === 'app.error')?.reason).toBe('startup')
    view.unmount()
  })

  it('labels a dropped socket as socket', async () => {
    const { view, socket } = await connectNativeSession()
    act(() => { socket.onclose?.({ code: 1006, reason: '' } as CloseEvent) })
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('connection বন্ধ'))
    expect(observed.find((event) => event.type === 'app.error')?.reason).toBe('socket')
    view.unmount()
  })
})
