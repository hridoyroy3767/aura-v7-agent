/**
 * Theme selection: dark (default) and light, persisted per user.
 *
 * The pre-paint script in index.html applies the stored choice before first render so the
 * page never flashes the wrong theme; this module is the React-side counterpart — it reads
 * the same storage key, applies the attribute, and drives the topbar toggle. Everything
 * fails safe to dark: no storage, no matchMedia, private mode — the app stays dark-first.
 */
export type Theme = 'dark' | 'light'

/** Keep in sync with the inline script in index.html. */
export const THEME_STORAGE_KEY = 'aura.theme.v1'

export function readStoredTheme(): Theme | null {
  try {
    const value = window.localStorage.getItem(THEME_STORAGE_KEY)
    return value === 'light' || value === 'dark' ? value : null
  } catch {
    return null
  }
}

export function systemTheme(): Theme {
  try {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return 'dark'
    return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

/** Stored choice wins; otherwise follow the OS; otherwise dark. */
export function initialTheme(): Theme {
  return readStoredTheme() ?? systemTheme()
}

export function applyTheme(theme: Theme): void {
  if (typeof document === 'undefined') return
  document.documentElement.setAttribute('data-theme', theme)
  document.documentElement.style.colorScheme = theme
}

export function storeTheme(theme: Theme): void {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme)
  } catch {
    // Private mode / disabled storage: the theme still applies for this session.
  }
}

export function toggleTheme(current: Theme): Theme {
  return current === 'dark' ? 'light' : 'dark'
}
