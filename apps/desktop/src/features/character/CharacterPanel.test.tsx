import { afterEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import CharacterPanel from './CharacterPanel'

afterEach(() => localStorage.clear())

describe('Character style settings', () => {
  it('starts on the reviewed default profile and explains that style cannot change safety', () => {
    render(<CharacterPanel />)
    expect((screen.getByRole('button', { name: /বন্ধুত্বপূর্ণ ও পরিষ্কার/ }) as HTMLButtonElement).getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByText(/permissions বা safety rules বদলাতে পারে না/)).toBeTruthy()
  })

  it('persists only a reviewed persona id and marks the selected style', () => {
    render(<CharacterPanel />)
    const concise = screen.getByRole('button', { name: /সংক্ষিপ্ত/ })
    fireEvent.click(concise)
    expect((concise as HTMLButtonElement).getAttribute('aria-pressed')).toBe('true')
    expect(localStorage.getItem('aura.persona.v1')).toBe('concise')
  })
})
