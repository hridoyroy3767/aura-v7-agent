/**
 * Every workspace view id in the Maya-style shell. Shared by the app router,
 * chat quick-actions and panels so a navigation target is always a known view.
 */
export const HOME_VIEWS = [
  'home', 'assistant', 'screen', 'memory', 'skills', 'character', 'settings',
  'business', 'phone', 'plugins',
] as const

export type HomeView = typeof HOME_VIEWS[number]

export function isHomeView(value: unknown): value is HomeView {
  return typeof value === 'string' && (HOME_VIEWS as readonly string[]).includes(value)
}
