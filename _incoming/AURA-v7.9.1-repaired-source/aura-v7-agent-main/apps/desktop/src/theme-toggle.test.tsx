import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import App from './App'

// Keep the real mock transport (it needs newId/validate from ipc); only the Tauri
// entry point is stubbed so the app falls back to the browser mock.
vi.mock('./lib/ipc', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./lib/ipc')>()),
  tauriTransport: () => null,
}))
vi.mock('./lib/runtime', () => ({ isDev: () => false, runtimeTransport: async () => null }))
vi.mock('@tauri-apps/api/core', () => ({ isTauri: () => false, invoke: vi.fn() }))

function clearThemeState() {
  window.localStorage.clear()
  document.documentElement.removeAttribute('data-theme')
  document.documentElement.style.colorScheme = ''
}

beforeEach(clearThemeState)
afterEach(() => {
  clearThemeState()
  vi.unstubAllGlobals()
})

describe('topbar theme toggle', () => {
  it('starts dark, flips to light with persistence, and flips back', async () => {
    render(<App />)
    await screen.findByRole('heading', { level: 1 })

    // Dark is the default: the pre-paint script and the React effect agree on the attribute.
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
    expect(document.documentElement.style.colorScheme).toBe('dark')

    const button = document.querySelector<HTMLButtonElement>('.topbar-theme')
    expect(button).not.toBeNull()
    expect(button!.textContent).toBe('☀')
    const labelBefore = button!.getAttribute('aria-label')
    expect(labelBefore).toBeTruthy()

    fireEvent.click(button!)
    expect(document.documentElement.getAttribute('data-theme')).toBe('light')
    expect(document.documentElement.style.colorScheme).toBe('light')
    expect(window.localStorage.getItem('aura.theme.v1')).toBe('light')
    expect(button!.textContent).toBe('☾')
    expect(button!.getAttribute('aria-label')).not.toBe(labelBefore)

    fireEvent.click(button!)
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
    expect(window.localStorage.getItem('aura.theme.v1')).toBe('dark')
    expect(button!.textContent).toBe('☀')
  })

  it('honours a stored light choice on mount', async () => {
    window.localStorage.setItem('aura.theme.v1', 'light')
    render(<App />)
    await screen.findByRole('heading', { level: 1 })
    expect(document.documentElement.getAttribute('data-theme')).toBe('light')
    expect(document.querySelector<HTMLButtonElement>('.topbar-theme')!.textContent).toBe('☾')
  })
})
