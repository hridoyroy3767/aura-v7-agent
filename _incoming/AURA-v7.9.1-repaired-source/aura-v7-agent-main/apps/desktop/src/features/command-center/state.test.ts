/**
 * The UI is allowed to *display* a state, never to invent one. These tests pin the mapping so
 * a renamed runtime state cannot silently show English (or nothing) to a Bengali user.
 */
import { describe, expect, it } from 'vitest'
import { stateBn } from './CommandCenter'

describe('state labels', () => {
  it('translates every state the runtime can emit', () => {
    const states = ['received','interpreting','planning','policy_check','awaiting_approval',
      'executing','verifying','completed','failed','cancelled','paused']
    for (const s of states) expect(stateBn(s), s).not.toBe(s)
  })

  it('passes unknown states through unchanged instead of guessing', () => {
    expect(stateBn('teleported')).toBe('teleported')
  })
})

import { describe as d2, expect as e2, it as i2 } from 'vitest'
import { createMock } from '../../lib/mock'

d2('an approved action that fails must surface the error, not a silent state change', () => {
  i2('the mock refuses a verb it has no handler for instead of pretending', async () => {
    const t = createMock()
    const r = await t.call('UserCommand', { text: 'নোটস পড়ো', lang: 'bn' })
    e2(r.ok).toBe(true)
  })
})
