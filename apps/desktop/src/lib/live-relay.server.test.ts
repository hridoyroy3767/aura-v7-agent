import { afterEach, describe, expect, it } from 'vitest'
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

  it('owns setup, forwards only realtime input, and exposes no tool execution path', () => {
    const browser = new FakeSocket()
    const google = new FakeSocket()
    browser.readyState = 1
    bindLiveConnection(browser, { apiKey: 'server-secret', model: 'gemini-test-live' }, google)
    google.open()
    expect(google.lastSent().setup.model).toBe('models/gemini-test-live')
    expect(google.lastSent().setup.tools).toBeUndefined()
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
})
