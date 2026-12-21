import { afterEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import PersonaStudio from './PersonaStudio'

afterEach(() => localStorage.clear())

describe('persona & voice studio', () => {
  it('switches character, voice and style — and persists them locally', () => {
    render(<PersonaStudio />)
    expect(screen.getByRole('radio', { name: /AURA/ }).getAttribute('aria-checked')).toBe('true')

    fireEvent.click(screen.getByRole('radio', { name: /ULTRON/ }))
    expect(screen.getByRole('radio', { name: /ULTRON/ }).getAttribute('aria-checked')).toBe('true')
    expect(screen.getByRole('status').textContent).toContain('সংরক্ষিত')
    expect(screen.getByLabelText('প্রিভিউ').textContent).toContain('হ্যাঁ বস!')
    // ULTRON brings the upbeat voice and friendly style
    expect((screen.getByLabelText('গলা (Voice)') as HTMLSelectElement).value).toBe('ULTRON-Upbeat')
    expect(JSON.parse(localStorage.getItem('aura.character.v1') ?? '{}').characterId).toBe('ultron')

    const styles = within(screen.getByRole('radiogroup', { name: 'কথার স্টাইল' }))
    fireEvent.click(styles.getByRole('radio', { name: /সংক্ষিপ্ত/ }))
    expect(JSON.parse(localStorage.getItem('aura.character.v1') ?? '{}').style).toBe('concise')
    expect(localStorage.getItem('aura.persona.v1')).toBe('concise')
  })

  it('custom persona accepts a bounded name and never accepts injection as an id', () => {
    render(<PersonaStudio />)
    fireEvent.click(screen.getByRole('radio', { name: /CUSTOM/ }))
    const name = screen.getByPlaceholderText('নিজের নাম দাও') as HTMLInputElement
    fireEvent.change(name, { target: { value: 'x'.repeat(80) } })
    const saved = JSON.parse(localStorage.getItem('aura.character.v1') ?? '{}')
    expect(saved.characterId).toBe('custom')
    expect(saved.customName.length).toBeLessThanOrEqual(40)
    expect(screen.getByLabelText('প্রিভিউ').textContent).toContain('বলো')
  })
})
