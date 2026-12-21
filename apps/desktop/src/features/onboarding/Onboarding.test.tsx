import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import Onboarding, {
  DEFAULT_PROFILE, isOnboardingDone, finishOnboarding, loadProfile, saveProfile, ONBOARDING_KEY, PROFILE_KEY,
} from './Onboarding'

afterEach(() => localStorage.clear())

describe('cinematic first-boot onboarding', () => {
  it('walks the six steps: wake → identity → character → voice → calibration → ready', async () => {
    render(<Onboarding />)
    expect(screen.getByText('AURA জেগে উঠছে…')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'শুরু করি →' }))

    // identity — the next step stays locked until a name is typed
    const next = screen.getByRole('button', { name: 'পরের ধাপ →' })
    expect((next as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByPlaceholderText('যেমন: হৃদয়'), { target: { value: 'হৃদয়' } })
    fireEvent.change(screen.getByPlaceholderText('AURA'), { target: { value: 'মায়া' } })
    fireEvent.click(screen.getByRole('button', { name: 'পরের ধাপ →' }))

    // character grid — picking ULTRON switches the voice too
    expect(screen.getByRole('radiogroup', { name: 'AURA-র পার্সোনা' })).toBeTruthy()
    fireEvent.click(screen.getByRole('radio', { name: /ULTRON/ }))
    fireEvent.click(screen.getByRole('button', { name: 'পরের ধাপ →' }))

    // voice step shows the character's wake line and both voice selects
    expect(screen.getByText(/হ্যাঁ বস! বলো আজ কী ধমাল করব/)).toBeTruthy()
    expect(screen.getByText(/ULTRON-Upbeat \(gemini-live\)/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'মাইক পরীক্ষা করো' }))
    expect(screen.getByRole('meter')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'পরের ধাপ →' }))

    // calibration — wake word editable, calibration is its own action
    fireEvent.change(screen.getByPlaceholderText('hey aura'), { target: { value: 'hey maya' } })
    fireEvent.click(screen.getByRole('button', { name: 'ক্যালিব্রেশন চালাও' }))
    expect(await screen.findByRole('button', { name: 'ক্যালিব্রেশন সম্পূর্ণ ✓' }, { timeout: 3000 })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'শেষ ধাপ →' }))
    expect(screen.getByText('সব হয়ে গেছে, হৃদয়!')).toBeTruthy()
    expect(screen.getByText('“hey maya”')).toBeTruthy()
  })

  it('skipping stores nothing but marks the flow done; profile helpers stay bounded', () => {
    const onDone = vi.fn()
    render(<Onboarding onDone={onDone} />)
    fireEvent.click(screen.getByRole('button', { name: 'সেটআপ পরে করব' }))
    expect(onDone).toHaveBeenCalled()
    expect(isOnboardingDone()).toBe(true)

    const saved = saveProfile({ ...DEFAULT_PROFILE, bossName: 'x'.repeat(80), agentName: '' })
    expect(saved.bossName.length).toBeLessThanOrEqual(40)
    expect(saved.agentName).toBe('AURA')
    expect(loadProfile().agentName).toBe('AURA')
    finishOnboarding()
    expect(localStorage.getItem(ONBOARDING_KEY)).toBe('done')
    expect(localStorage.getItem(PROFILE_KEY)).toBeTruthy()
  })

  it('recovers from corrupted profile storage with safe defaults', () => {
    localStorage.setItem(PROFILE_KEY, '{broken')
    expect(loadProfile()).toEqual(DEFAULT_PROFILE)
  })
})
