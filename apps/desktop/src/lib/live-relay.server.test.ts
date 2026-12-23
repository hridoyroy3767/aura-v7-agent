import { afterEach, describe, expect, it, vi } from 'vitest'
import { bindLiveConnection, getLiveConfig, validateLiveUpgrade, type LiveSocket } from './live-relay.server'

const originalKey = process.env.GEMINI_API_KEY

afterEach(() => {
  if (originalKey === undefined) delete process.env.GEMINI_API_KEY
  else process.env.GEMINI_API_KEY = originalKey
})

class FakeSocket implements LiveSocket {
  readyState = 0
  sent: string[] = []
  messages: Array<(data: unknown) => void> = []
  opens: Array<() => void> = []
  closes: Array<() => void> = []
  errors: Array<() => void> = []
  send(data: string) { this.sent.push(data) }
  close() { this.readyState = 3; for (const handler of this.closes) handler() }
  onOpen(handler: () => void) { this.opens.push(handler) }
  onMessage(handler: (data: unknown) => void) { this.messages.push(handler) }
  onClose(handler: () => void) { this.closes.push(handler) }
  onError(handler: () => void) { this.errors.push(handler) }
  open() { this.readyState = 1; for (const handler of this.opens) handler() }
  receive(value: unknown) { for (const handler of this.messages) handler(JSON.stringify(value)) }
  lastSent() { return JSON.parse(this.sent[this.sent.length - 1] ?? '{}') }
}

describe('Gemini Live relay boundary', () => {
  it('accepts same-origin WebSocket upgrade only', () => {
    expect(validateLiveUpgrade(new Request('https://app.example/api/live', {
      method: 'GET', headers: { origin: 'https://app.example', upgrade: 'websocket' },
    }))).toBeNull()
    expect(validateLiveUpgrade(new Request('https://app.example/api/live', {
      method: 'GET', headers: { origin: 'https://evil.example', upgrade: 'websocket' },
    }))?.status).toBe(403)
  })

  it('rejects missing origin, non-GET methods, and non-WebSocket requests', () => {
    expect(validateLiveUpgrade(new Request('https://app.example/api/live', {
      method: 'GET', headers: { upgrade: 'websocket' },
    }))?.status).toBe(403)
    expect(validateLiveUpgrade(new Request('https://app.example/api/live', {
      method: 'POST', headers: { origin: 'https://app.example', upgrade: 'websocket' },
    }))?.status).toBe(426)
    expect(validateLiveUpgrade(new Request('https://app.example/api/live', {
      method: 'GET', headers: { origin: 'https://app.example' },
    }))?.status).toBe(426)
  })

  it('requires GEMINI_API_KEY on the server and never returns it as client status', () => {
    delete process.env.GEMINI_API_KEY
    expect(() => getLiveConfig()).toThrow(/GEMINI_API_KEY/)
    process.env.GEMINI_API_KEY = 'test-key-not-a-real-secret'
    expect(getLiveConfig()).toMatchObject({ apiKey: 'test-key-not-a-real-secret' })
  })

  it('owns setup, declares the curated voice tools, and forwards only realtime input', () => {
    const browser = new FakeSocket()
    const google = new FakeSocket()
    browser.readyState = 1
    bindLiveConnection(browser, { apiKey: 'server-secret', model: 'gemini-test-live', ipcBase: 'http://127.0.0.1:5199' }, google)
    google.open()
    expect(google.lastSent().setup.model).toBe('models/gemini-test-live')
    const declared = (google.lastSent().setup.tools?.[0]?.functionDeclarations ?? []).map((t: { name: string }) => t.name)
    expect(declared).toEqual(['open_app', 'set_volume', 'set_brightness', 'get_volume', 'set_mute', 'adjust_volume', 'play_youtube', 'scroll', 'media_control', 'list_browser_tabs', 'system_doctor', 'recall_memory', 'get_weather', 'take_screenshot', 'get_system_status', 'open_url', 'open_windows_settings', 'search_web', 'get_latest_news', 'list_wifi_networks'])
    expect(declared).not.toContain('run_shell')
    expect(declared).not.toContain('click_at')
    google.receive({ setupComplete: {} })
    expect(JSON.parse(browser.sent[0] ?? '{}')).toEqual({ type: 'app.connected' })
    google.receive({ serverContent: { outputTranscription: { text: 'হ্যালো' } } })
    expect(browser.sent.some((item) => item.includes('হ্যালো'))).toBe(true)
    browser.receive({ realtimeInput: { audio: { data: 'AA==', mimeType: 'audio/pcm;rate=16000' } } })
    expect(google.lastSent().realtimeInput.audio.mimeType).toBe('audio/pcm;rate=16000')
    expect(browser.sent.join('')).not.toContain('server-secret')
    browser.receive({ setup: { model: 'attacker-selected-model' } })
    expect(browser.readyState).toBe(3)
  })

  it('routes a model toolCall through IPC ToolInvoke and answers upstream', async () => {
    const browser = new FakeSocket()
    const google = new FakeSocket()
    browser.readyState = 1
    const fetchMock = vi.fn(async (input: string | URL, _init?: RequestInit): Promise<Response> => {
      const url = String(input)
      if (url.endsWith('/session-token')) {
        return new Response(JSON.stringify({ token: 'tok' }), { status: 200 })
      }
      return new Response(JSON.stringify({ v: 7, id: 'x', ok: true, result: { level: 30, muted: false } }), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)
    try {
      bindLiveConnection(browser, { apiKey: 'k', model: 'm', ipcBase: 'http://runtime' }, google)
      google.open()
      google.receive({ toolCall: { functionCalls: [{ id: 'fc1', name: 'get_volume', args: {} }] } })
      await vi.waitFor(() => {
        expect(google.sent.some((item) => item.includes('toolResponse'))).toBe(true)
      })
      const response = JSON.parse(google.sent.find((item) => item.includes('toolResponse')) ?? '{}')
      expect(response.toolResponse.functionResponses[0].id).toBe('fc1')
      expect(response.toolResponse.functionResponses[0].name).toBe('get_volume')
      expect(JSON.parse(response.toolResponse.functionResponses[0].response.output).ok).toBe(true)
      expect(fetchMock.mock.calls.some(([u]) => String(u).endsWith('/ipc'))).toBe(true)
      const ipcCall = fetchMock.mock.calls.find(([u]) => String(u).endsWith('/ipc'))
      const envelope = JSON.parse(String(ipcCall?.[1]?.body))
      expect(envelope.op).toBe('ToolInvoke')
      expect(envelope.payload).toEqual({ verb: 'get_volume', args: {} })
      expect(browser.sent.some((item) => item.includes('"app.tool"'))).toBe(true)
    } finally {
      vi.unstubAllGlobals()
    }
  })
})
