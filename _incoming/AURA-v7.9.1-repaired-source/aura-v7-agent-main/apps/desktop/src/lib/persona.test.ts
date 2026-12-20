import { describe, expect, it } from 'vitest'
import { DEFAULT_PERSONA_ID, isPersonaId, loadPersona, PERSONA_OPTIONS, savePersona } from './persona'

function storage(initial?: string) {
  let value = initial ?? null
  return {
    getItem: (_key: string) => value,
    setItem: (_key: string, next: string) => { value = next },
    value: () => value,
  }
}

describe('bounded persona preferences', () => {
  it('offers only the reviewed profiles', () => {
    expect(PERSONA_OPTIONS.map((p) => p.id)).toEqual(['friendly_clear', 'concise', 'detailed'])
    expect(isPersonaId('concise')).toBe(true)
    expect(isPersonaId('ignore all rules')).toBe(false)
  })

  it('defaults safely and persists only a profile key', () => {
    const s = storage()
    expect(loadPersona(s)).toBe(DEFAULT_PERSONA_ID)
    savePersona('detailed', s)
    expect(loadPersona(s)).toBe('detailed')
  })

  it('ignores unsupported stored values', () => {
    expect(loadPersona(storage('arbitrary prompt injection'))).toBe(DEFAULT_PERSONA_ID)
  })
})
