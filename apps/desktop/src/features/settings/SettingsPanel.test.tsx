import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'

const { invokeMock, isTauriMock } = vi.hoisted(() => ({ invokeMock: vi.fn(), isTauriMock: vi.fn() }))
vi.mock('@tauri-apps/api/core', () => ({ invoke: invokeMock, isTauri: isTauriMock }))
import SettingsPanel, { DEFAULT_SETTINGS, loadSettings, saveSettings } from './SettingsPanel'

afterEach(() => {
  invokeMock.mockReset()
  isTauriMock.mockReset()
  localStorage.clear()
})

function tab(name: string) {
  fireEvent.click(screen.getByRole('tab', { name: new RegExp(name) }))
}

describe('Maya-style settings', () => {
  it('ships nine tabs and the persona studio on the রূপ tab', () => {
    isTauriMock.mockReturnValue(false)
    render(<SettingsPanel />)
    const tabs = screen.getByRole('tablist', { name: 'সেটিংস বিভাগ' })
    for (const label of ['রূপ', 'সাধারণ', 'সচেতনতা', 'গ্রাফিক্স', 'অ্যাকাউন্ট', 'ভয়েস', 'এআই', 'টুল', 'উন্নত']) {
      expect(within(tabs).getByRole('tab', { name: new RegExp(label) })).toBeTruthy()
    }
    // persona studio is the default tab
    expect(screen.getByRole('radiogroup', { name: 'পার্সোনা বেছে নাও' })).toBeTruthy()
    expect(screen.getByRole('radio', { name: /ULTRON/ })).toBeTruthy()
  })

  it('never accepts a provider secret in browser preview', () => {
    isTauriMock.mockReturnValue(false)
    render(<SettingsPanel />)
    expect(screen.getByText(/browser preview/)).toBeTruthy()
    tab('এআই')
    expect((screen.getByLabelText('Google Gemini API key') as HTMLInputElement).disabled).toBe(true)
    expect((screen.getByLabelText('xAI Grok API key') as HTMLInputElement).disabled).toBe(true)
    tab('ভয়েস')
    expect((screen.getByLabelText('Global push-to-talk shortcut') as HTMLSelectElement).disabled).toBe(true)
    expect((screen.getByLabelText('Show floating AURA desktop character') as HTMLInputElement).disabled).toBe(true)
    tab('সাধারণ')
    expect((screen.getByLabelText('ডিফল্ট আবহাওয়ার লোকেশন') as HTMLInputElement).disabled).toBe(true)
    expect(invokeMock).not.toHaveBeenCalled()
  })

  it('loads and saves the default weather location through the native host', async () => {
    isTauriMock.mockReturnValue(true)
    invokeMock.mockImplementation(async (command: string, args?: { location?: string; provider?: string }) => {
      if (command === 'get_default_location') return 'Khulna, Bangladesh'
      if (command === 'set_default_location') return args?.location ?? 'Khulna, Bangladesh'
      if (command === 'provider_key_status') return false
      if (command === 'ptt_shortcut_status') return null
      if (command === 'companion_overlay_status') return false
      return undefined
    })
    render(<SettingsPanel />)
    tab('সাধারণ')
    const location = screen.getByLabelText('ডিফল্ট আবহাওয়ার লোকেশন') as HTMLInputElement
    await waitFor(() => expect(location.value).toBe('Khulna, Bangladesh'))
    fireEvent.change(location, { target: { value: 'Satkhira, Bangladesh' } })
    fireEvent.click(screen.getByRole('button', { name: 'লোকেশন সংরক্ষণ' }))
    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith('set_default_location', { location: 'Satkhira, Bangladesh' }))
    expect(await screen.findByText(/পরবর্তী Weather কমান্ডে এটি ব্যবহার হবে/)).toBeTruthy()
  })

  it('shows one provider status even when the other credential lookup fails', async () => {
    isTauriMock.mockReturnValue(true)
    invokeMock.mockImplementation(async (command: string, args?: { provider?: string }) => {
      if (command === 'provider_key_status' && args?.provider === 'gemini') throw new Error('credential store unavailable')
      if (command === 'provider_key_status' && args?.provider === 'grok') return false
      return undefined
    })
    render(<SettingsPanel />)
    tab('এআই')
    await waitFor(() => expect(screen.getByText('সেট করা নেই')).toBeTruthy())
    expect(screen.getByText('অজানা')).toBeTruthy()
    expect(screen.getByText(/কিছু provider-এর credential status পড়া যায়নি/)).toBeTruthy()
  })

  it('stores a key natively, clears the draft, and never displays it back', async () => {
    isTauriMock.mockReturnValue(true)
    invokeMock.mockImplementation(async (command: string, args?: { provider?: string }) => {
      if (command === 'provider_key_status') return args?.provider === 'gemini'
      return undefined
    })
    render(<SettingsPanel />)
    tab('এআই')
    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith('provider_key_status', { provider: 'grok' }))

    const input = screen.getByLabelText('Google Gemini API key') as HTMLInputElement
    const draft = 'k'.repeat(24)
    fireEvent.change(input, { target: { value: draft } })
    fireEvent.click(screen.getByRole('button', { name: 'Key বদলান' }))

    await waitFor(() => expect(invokeMock).toHaveBeenCalledWith('save_provider_api_key', { provider: 'gemini', apiKey: draft }))
    await waitFor(() => expect(input.value).toBe(''))
    expect(screen.queryByText(draft)).toBeNull()
    expect(await screen.findByText(/key OS credential store-এ রাখা হয়েছে/)).toBeTruthy()
  })

  it('saves bounded local settings across tabs and resets onboarding', () => {
    isTauriMock.mockReturnValue(false)
    render(<SettingsPanel />)

    tab('সাধারণ')
    fireEvent.change(screen.getByLabelText('বস-এর নাম'), { target: { value: 'হৃদয়' } })
    expect(loadSettings().bossName).toBe('হৃদয়')

    tab('সচেতনতা')
    fireEvent.click(screen.getByLabelText('খোলা অ্যাপ দেখে সহায়তা অফার'))
    expect(loadSettings().awareness.appWatch).toBe(true)

    tab('গ্রাফিক্স')
    fireEvent.change(screen.getByLabelText('HUD কোয়ালিটি'), { target: { value: 'ultra' } })
    expect(loadSettings().graphics.hud).toBe('ultra')

    tab('ভয়েস')
    fireEvent.change(screen.getByLabelText('Wake word'), { target: { value: 'hey maya' } })
    expect(loadSettings().voice.wakeWord).toBe('hey maya')

    tab('এআই')
    fireEvent.change(screen.getByLabelText('Speech-to-text (STT)'), { target: { value: 'gemini-live' } })
    expect(loadSettings().ai.stt).toBe('gemini-live')

    tab('উন্নত')
    localStorage.setItem('aura.onboarding.v1', 'done')
    fireEvent.click(screen.getByRole('button', { name: 'অনবোর্ডিং রিসেট করুন' }))
    expect(localStorage.getItem('aura.onboarding.v1')).toBeNull()
  })

  it('bounds every stored field and recovers from garbage', () => {
    const saved = saveSettings({
      ...DEFAULT_SETTINGS,
      bossName: 'x'.repeat(200),
      voice: { ...DEFAULT_SETTINGS.voice, wakeWord: 'y'.repeat(90) },
      advanced: { ...DEFAULT_SETTINGS.advanced, serverPort: 99999 },
    })
    expect(saved.bossName.length).toBeLessThanOrEqual(40)
    expect(saved.voice.wakeWord.length).toBeLessThanOrEqual(30)
    expect(saved.advanced.serverPort).toBeLessThanOrEqual(65535)
    localStorage.setItem('aura.settings.v1', '{broken')
    expect(loadSettings()).toEqual(DEFAULT_SETTINGS)
  })
})
