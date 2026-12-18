import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  THEME_STORAGE_KEY,
  applyTheme,
  initialTheme,
  readStoredTheme,
  storeTheme,
  systemTheme,
  toggleTheme,
} from './theme'

afterEach(() => {
  window.localStorage.clear()
  document.documentElement.removeAttribute('data-theme')
  document.documentElement.style.colorScheme = ''
  vi.unstubAllGlobals()
})

describe('theme selection', () => {
  it('reads only valid stored values and treats junk as absent', () => {
    expect(readStoredTheme()).toBeNull()
    window.localStorage.setItem(THEME_STORAGE_KEY, 'light')
    expect(readStoredTheme()).toBe('light')
    window.localStorage.setItem(THEME_STORAGE_KEY, 'dark')
    expect(readStoredTheme()).toBe('dark')
    window.localStorage.setItem(THEME_STORAGE_KEY, 'sepia')
    expect(readStoredTheme()).toBeNull()
  })

  it('falls back to the OS preference, then to dark', () => {
    // jsdom's matchMedia always reports no match — dark.
    expect(systemTheme()).toBe('dark')
    expect(initialTheme()).toBe('dark')

    vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: true })))
    expect(systemTheme()).toBe('light')

    // A stored choice beats the OS preference.
    window.localStorage.setItem(THEME_STORAGE_KEY, 'dark')
    expect(initialTheme()).toBe('dark')
    window.localStorage.setItem(THEME_STORAGE_KEY, 'light')
    expect(initialTheme()).toBe('light')
  })

  it('applies the theme to the document element', () => {
    applyTheme('light')
    expect(document.documentElement.getAttribute('data-theme')).toBe('light')
    expect(document.documentElement.style.colorScheme).toBe('light')
    applyTheme('dark')
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
    expect(document.documentElement.style.colorScheme).toBe('dark')
  })

  it('persists the choice and toggles both ways', () => {
    storeTheme('light')
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('light')
    expect(toggleTheme('dark')).toBe('light')
    expect(toggleTheme('light')).toBe('dark')
  })
})
