import { describe, expect, it } from 'vitest'
import { detectCommandLanguage } from './language'

describe('detectCommandLanguage', () => {
  it('selects Bengali for Bengali text', () => {
    expect(detectCommandLanguage('আজকের আবহাওয়া বলো')).toBe('bn')
  })
  it('selects English for English text', () => {
    expect(detectCommandLanguage('Open Chrome and search for weather')).toBe('en')
  })
  it('keeps mixed Bangla-English as Bengali', () => {
    expect(detectCommandLanguage('Chrome খোলো please')).toBe('bn')
  })
  it('defaults empty text to English', () => {
    expect(detectCommandLanguage('')).toBe('en')
  })
})
