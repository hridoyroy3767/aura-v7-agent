import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import VoicePanel, { type VoicePresence } from './VoicePanel'
import type { Transport } from '../../lib/ipc'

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

function stubTransport(
  call?: (op: string, payload: Record<string, unknown>) => Promise<unknown>,
): Transport {
  return {
    kind: 'mock',
    async call(op, payload) {
      if (call) return await call(op, payload) as never
      return { v: 7, id: 'test', op, ok: true } as never
    },
  }
}

async function startConnectedVoice(
  transport?: Transport,
  onPresenceChange?: (presence: VoicePresence) => void,
  pttShortcut: string | null = null,
) {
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
  const view = render(<VoicePanel transport={transport ?? stubTransport()} onPresenceChange={onPresenceChange} pttShortcut={pttShortcut} />)
  fireEvent.click(screen.getByRole('checkbox'))
  await waitFor(() => expect((screen.getByRole('button', { name: 'কথা শুরু করুন' }) as HTMLButtonElement).disabled).toBe(false))
  fireEvent.click(screen.getByRole('button', { name: 'কথা শুরু করুন' }))
  await waitFor(() => expect(FakeWebSocket.latest).not.toBeNull())
  const socket = FakeWebSocket.latest!
  socket.open()
  return { view, socket, track }
}

function feed(socket: FakeWebSocket, payload: unknown) {
  return act(async () => { socket.onmessage?.({ data: JSON.stringify(payload) } as MessageEvent) })
}

describe('live voice UI consent', () => {
  it('does not request microphone access until the user acknowledges the disclosure and relay is configured', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ configured: true }) }))
    render(<VoicePanel transport={stubTransport()} />)
    const start = screen.getByRole('button', { name: 'কথা শুরু করুন' }) as HTMLButtonElement
    expect(start.disabled).toBe(true)
    expect(screen.getByText(/অডিও ও transcript সরাসরি Google Gemini Live API/)).toBeTruthy()
    expect(screen.getByText(/একই নীতি ও অনুমোদন প্রযোজ্য/)).toBeTruthy()
    expect(screen.getByText(/কমান্ড হিসেবে পাঠান/)).toBeTruthy()
    fireEvent.click(screen.getByRole('checkbox'))
    await waitFor(() => expect(start.disabled).toBe(false))
  })

  it('keeps the microphone button disabled when the server has no relay key', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ configured: false }) }))
    render(<VoicePanel transport={stubTransport()} />)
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
    const view = render(<VoicePanel transport={stubTransport()} />)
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
    expect(screen.queryByRole('textbox', { name: 'লাইন 1 সংশোধন' })).toBeNull()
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
    expect(screen.queryByRole('textbox', { name: 'লাইন 1 সংশোধন' })).toBeNull()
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

  it('publishes voice activity to the persistent character and resets it on close', async () => {
    const onPresenceChange = vi.fn<(presence: VoicePresence) => void>()
    const { view, socket } = await startConnectedVoice(undefined, onPresenceChange)
    await feed(socket, { setupComplete: {} })
    await waitFor(() => expect(onPresenceChange).toHaveBeenLastCalledWith('active'))

    fireEvent.click(screen.getByRole('button', { name: 'মাইক বন্ধ করুন' }))
    await waitFor(() => expect(onPresenceChange).toHaveBeenLastCalledWith('muted'))
    view.unmount()
    expect(onPresenceChange).toHaveBeenLastCalledWith('idle')
  })

  it('starts muted when push-to-talk is explicitly enabled', async () => {
    const { view, socket, track } = await startConnectedVoice(undefined, undefined, 'Alt+Shift+Space')
    await feed(socket, { setupComplete: {} })
    expect(track.enabled).toBe(false)
    expect(screen.getByRole('status').textContent).toContain('মাইক বন্ধ')
    view.unmount()
  })
})

describe('voice → command bridge (gap G3)', () => {
  const userLine = { serverContent: { inputTranscription: { text: 'ফাইলটা পড়ে শোনাও' } } }
  const assistantLine = { serverContent: { outputTranscription: { text: 'ঠিক আছে' } } }
  const plan = {
    provider: 'fixture',
    steps: [{ verb: 'read', args: { path: 'a.txt' }, verdict: 'ALLOW', risk_class: 'R0', scope: 'read' }],
    blocked: [], needs_approval: 0, denied: 0,
  }

  it('offers the bridge only on user lines and submits reviewed text as user intent', async () => {
    const calls: { op: string; payload: Record<string, unknown> }[] = []
    const transport = stubTransport(async (op, payload) => {
      calls.push({ op, payload })
      return { v: 7, id: 'test', op, ok: true, result: { task_id: 't1', state: 'completed', plan } }
    })
    const { view, socket } = await startConnectedVoice(transport)
    await feed(socket, userLine)
    await feed(socket, assistantLine)
    await screen.findByText('ফাইলটা পড়ে শোনাও')

    expect(screen.getByRole('button', { name: 'লাইন 1 কমান্ড হিসেবে পাঠান' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'লাইন 2 কমান্ড হিসেবে পাঠান' })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'লাইন 1 কমান্ড হিসেবে পাঠান' }))
    await screen.findByText('কমান্ডের ফল')
    expect(calls).toHaveLength(1)
    const first = calls[0]
    expect(first?.op).toBe('UserCommand')
    expect(first?.payload).toMatchObject({
      text: 'ফাইলটা পড়ে শোনাও', lang: 'bn', untrusted_source: false,
    })
    expect(typeof first?.payload.persona_id).toBe('string')
    expect(screen.getByText(/সম্পন্ন/)).toBeTruthy()
    expect(screen.getByText('ALLOW')).toBeTruthy()
    view.unmount()
  })

  it('an approval raised by a voice command is decided right here through ConfirmResult', async () => {
    const calls: { op: string; payload: Record<string, unknown> }[] = []
    const transport = stubTransport(async (op, payload) => {
      calls.push({ op, payload })
      if (op === 'UserCommand') {
        return {
          v: 7, id: 'test', op, ok: true,
          result: {
            task_id: 't2', state: 'awaiting_approval', plan,
            approvals: [{ approval_id: 'ap1', verb: 'write', args: { path: 'x' }, risk_class: 'R2', expires_at: 4102444800 }],
          },
        }
      }
      return { v: 7, id: 'test', op, ok: true, result: { task_id: 't2', state: 'completed' } }
    })
    const { view, socket } = await startConnectedVoice(transport)
    await feed(socket, userLine)
    await screen.findByText('ফাইলটা পড়ে শোনাও')
    fireEvent.click(screen.getByRole('button', { name: 'লাইন 1 কমান্ড হিসেবে পাঠান' }))
    expect(calls[0]?.payload.untrusted_source).toBe(false)

    const approve = await screen.findByRole('button', { name: 'হ্যাঁ, চালাও' })
    fireEvent.click(approve)
    await waitFor(() => expect(calls).toHaveLength(2))
    expect(calls[1]).toMatchObject({
      op: 'ConfirmResult', payload: { approval_id: 'ap1', decision: 'approve' },
    })
    await screen.findByText(/সম্পন্ন/)
    view.unmount()
  })

  it('a refused command shows the error honestly instead of a silent nothing', async () => {
    const transport = stubTransport(async (op) => ({
      v: 7, id: 'test', op, ok: false,
      error: { code: 'E_POLICY_DENY', message: 'এই কাজের অনুমোদন নেই' },
    }))
    const { view, socket } = await startConnectedVoice(transport)
    await feed(socket, userLine)
    await screen.findByText('ফাইলটা পড়ে শোনাও')
    fireEvent.click(screen.getByRole('button', { name: 'লাইন 1 কমান্ড হিসেবে পাঠান' }))
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('E_POLICY_DENY')
    expect(alert.textContent).toContain('এই কাজের অনুমোদন নেই')
    view.unmount()
  })
})

describe('typed command box (v7.2)', () => {
  const plan = {
    provider: 'local',
    steps: [{ verb: 'open_url', args: { url: 'https://www.youtube.com' }, verdict: 'ALLOW', risk_class: 'R1', scope: 'local-reversible' }],
    blocked: [], needs_approval: 0, denied: 0,
  }

  it('sends typed text as trusted UserCommand and shows the outcome', async () => {
    const calls: { op: string; payload: Record<string, unknown> }[] = []
    const transport = stubTransport(async (op, payload) => {
      calls.push({ op, payload })
      return { v: 7, id: 'test', op, ok: true, result: { task_id: 't2', state: 'completed', plan } }
    })
    render(<VoicePanel transport={transport} />)

    const input = screen.getByLabelText('AURA-কে কমান্ড লিখুন')
    fireEvent.change(input, { target: { value: 'ইউটিউব খোলো' } })
    fireEvent.click(screen.getByRole('button', { name: 'পাঠান' }))

    await screen.findByText('কমান্ডের ফল')
    expect(calls).toHaveLength(1)
    expect(calls[0]?.op).toBe('UserCommand')
    // typed intent is trusted: unlike the voice bridge, no untrusted_source flag
    expect(calls[0]?.payload).toMatchObject({ text: 'ইউটিউব খোলো', lang: 'bn' })
    expect(calls[0]?.payload.untrusted_source).toBeUndefined()
    expect(screen.getByText(/সম্পন্ন/)).toBeTruthy()
  })

  it('sends English typed commands with an English language hint', async () => {
    const calls: { op: string; payload: Record<string, unknown> }[] = []
    const transport = stubTransport(async (op, payload) => {
      calls.push({ op, payload })
      return { v: 7, id: 'test', op, ok: true, result: { task_id: 't3', state: 'completed', plan } }
    })
    render(<VoicePanel transport={transport} />)
    fireEvent.change(screen.getByLabelText('AURA-কে কমান্ড লিখুন'), {
      target: { value: 'Open Chrome and search for today weather' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'পাঠান' }))
    await screen.findByText('কমান্ডের ফল')
    expect(calls[0]?.payload).toMatchObject({
      text: 'Open Chrome and search for today weather', lang: 'en',
    })
  })

  it('an empty box cannot be sent and the runtime error is shown honestly', async () => {
    const transport = stubTransport(async (op) => {
      throw new Error('pipe down')
    })
    render(<VoicePanel transport={transport} />)
    const button = screen.getByRole('button', { name: 'পাঠান' }) as HTMLButtonElement
    expect(button.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('AURA-কে কমান্ড লিখুন'), { target: { value: 'status' } })
    expect(button.disabled).toBe(false)
    fireEvent.click(button)
    await screen.findByText(/E_TOOL_FAILED/)
    expect(screen.getByText(/রানটাইমের সাথে সংযোগ হয়নি/)).toBeTruthy()
  })
})
