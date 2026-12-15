import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import VoicePanel from './VoicePanel'

afterEach(() => vi.unstubAllGlobals())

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
