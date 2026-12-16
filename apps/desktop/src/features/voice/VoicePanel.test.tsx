import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import VoicePanel from './VoicePanel'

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

afterEach(() => {
  vi.unstubAllGlobals()
  FakeWebSocket.latest = null
})

async function startConnectedVoice() {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ configured: true }) }))
  vi.stubGlobal('WebSocket', FakeWebSocket)
  const track = { enabled: true, stop: vi.fn() }
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: vi.fn(async () => ({ getTracks: () => [track], getAudioTracks: () => [track] })) } })
  class FakeAudioContext {
    state = 'running'
    sampleRate = 48000
    currentTime = 0
    destination = {}
    resume = vi.fn(async () => {})
    close = vi.fn(async () => {})
    createMediaStreamSource = vi.fn(() => ({ connect: vi.fn(), disconnect: vi.fn() }))
    createScriptProcessor = vi.fn(() => ({ connect: vi.fn(), disconnect: vi.fn(), onaudioprocess: null as (() => void) | null }))
    createGain = vi.fn(() => ({ gain: { value: 1 }, connect: vi.fn(), disconnect: vi.fn() }))
  }
  vi.stubGlobal('AudioContext', FakeAudioContext)
  const view = render(<VoicePanel />)
  fireEvent.click(screen.getByRole('checkbox'))
  await waitFor(() => expect((screen.getByRole('button', { name: 'কথা শুরু করুন' }) as HTMLButtonElement).disabled).toBe(false))
  fireEvent.click(screen.getByRole('button', { name: 'কথা শুরু করুন' }))
  await waitFor(() => expect(FakeWebSocket.latest).not.toBeNull())
  const socket = FakeWebSocket.latest!
  socket.open()
  return { view, socket }
}

function feed(socket: FakeWebSocket, payload: unknown) {
  return act(async () => { socket.onmessage?.({ data: JSON.stringify(payload) } as MessageEvent) })
}

describe('live voice UI consent', () => {
  it('does not request microphone access until the user acknowledges the disclosure and relay is configured', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ configured: true }) }))
    render(<VoicePanel />)
    const start = screen.getByRole('button', { name: 'কথা শুরু করুন' }) as HTMLButtonElement
    expect(start.disabled).toBe(true)
    expect(screen.getByText(/অডিও ও transcript সরাসরি Google Gemini Live API/)).toBeTruthy()
    expect(screen.getByText(/এই মোড কম্পিউটারে কোনো কাজ চালায় না/)).toBeTruthy()
    fireEvent.click(screen.getByRole('checkbox'))
    await waitFor(() => expect(start.disabled).toBe(false))
  })

  it('keeps the microphone button disabled when the server has no relay key', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ configured: false }) }))
    render(<VoicePanel />)
    await screen.findByText(/GEMINI_API_KEY/)
    expect((screen.getByRole('button', { name: 'কথা শুরু করুন' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('does not ask for microphone access until server readiness, consent, and Start', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ configured: true }) }))
    const getUserMedia = vi.fn(() => new Promise<MediaStream>(() => {}))
    vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } })
    class FakeAudioContext {
      state = 'running'
      sampleRate = 48000
      resume = vi.fn(async () => {})
      close = vi.fn(async () => {})
    }
    vi.stubGlobal('AudioContext', FakeAudioContext)
    const view = render(<VoicePanel />)
    const start = screen.getByRole('button', { name: 'কথা শুরু করুন' }) as HTMLButtonElement
    expect(start.disabled).toBe(true)
    expect(getUserMedia).not.toHaveBeenCalled()
    fireEvent.click(start)
    expect(getUserMedia).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('checkbox'))
    await waitFor(() => expect(start.disabled).toBe(false))
    fireEvent.click(start)
    await waitFor(() => expect(getUserMedia).toHaveBeenCalledTimes(1))
    view.unmount()
  })
})

describe('transcript correction (P3 gate: read and correct)', () => {
  it('shows a live transcript line and lets the user correct it', async () => {
    const { view, socket } = await startConnectedVoice()
    await feed(socket, { serverContent: { inputTranscription: { text: 'আমি বললাম হ্যালো' } } })
    await screen.findByText('আমি বললাম হ্যালো')

    fireEvent.click(screen.getByRole('button', { name: 'লাইন 1 সংশোধন করুন' }))
    const textarea = screen.getByRole('textbox', { name: 'লাইন 1 সংশোধন' }) as HTMLTextAreaElement
    fireEvent.change(textarea, { target: { value: 'আমি বললাম — ঠিক করা বাক্য' } })
    fireEvent.click(screen.getByRole('button', { name: 'সংরক্ষণ' }))

    expect(screen.getByText('আমি বললাম — ঠিক করা বাক্য')).toBeTruthy()
    expect(screen.queryByText('আমি বললাম হ্যালো')).toBeNull()
    expect(screen.queryByRole('textbox')).toBeNull()
    view.unmount()
  })

  it('cancel restores the original line and an empty draft cannot be saved', async () => {
    const { view, socket } = await startConnectedVoice()
    await feed(socket, { serverContent: { outputTranscription: { text: 'নমস্কার, কীভাবে সাহায্য করব?' } } })
    await screen.findByText('নমস্কার, কীভাবে সাহায্য করব?')

    fireEvent.click(screen.getByRole('button', { name: 'লাইন 1 সংশোধন করুন' }))
    const textarea = screen.getByRole('textbox', { name: 'লাইন 1 সংশোধন' }) as HTMLTextAreaElement
    const save = screen.getByRole('button', { name: 'সংরক্ষণ' }) as HTMLButtonElement
    expect(save.disabled).toBe(false)
    fireEvent.change(textarea, { target: { value: '   ' } })
    expect((screen.getByRole('button', { name: 'সংরক্ষণ' }) as HTMLButtonElement).disabled).toBe(true)

    fireEvent.change(textarea, { target: { value: 'ভুল লেখা' } })
    fireEvent.click(screen.getByRole('button', { name: 'বাতিল' }))
    expect(screen.getByText('নমস্কার, কীভাবে সাহায্য করব?')).toBeTruthy()
    expect(screen.queryByRole('textbox')).toBeNull()
    view.unmount()
  })

  it('keeps the mic state visible in the status chip while muted', async () => {
    const { view, socket } = await startConnectedVoice()
    await feed(socket, { setupComplete: {} })
    await screen.findByText('AURA শুনছে — কথা বলুন')
    expect(screen.getByRole('status').textContent).not.toContain('মাইক বন্ধ')

    fireEvent.click(screen.getByRole('button', { name: 'মাইক বন্ধ করুন' }))
    expect(screen.getByRole('status').textContent).toContain('মাইক বন্ধ')
    expect(screen.getByRole('button', { name: 'মাইক চালু করুন' })).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'মাইক চালু করুন' }))
    expect(screen.getByRole('status').textContent).not.toContain('মাইক বন্ধ')
    view.unmount()
  })
})
