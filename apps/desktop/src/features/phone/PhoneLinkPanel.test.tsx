import { afterEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import PhoneLinkPanel, { DEFAULT_PHONE, loadPhone, savePhone } from './PhoneLinkPanel'

afterEach(() => localStorage.clear())

describe('phone link settings', () => {
  it('generates a pairing code and persists channel config locally', () => {
    render(<PhoneLinkPanel />)
    fireEvent.click(screen.getByRole('button', { name: 'নতুন কোড' }))
    expect((screen.getByLabelText('পেয়ারিং কোড') as HTMLInputElement).value).toMatch(/^[A-Z0-9]{4}-[A-Z0-9]{4}$/)
    fireEvent.change(screen.getByLabelText('Telegram bot token'), { target: { value: 'tok-123' } })
    fireEvent.change(screen.getByLabelText('WhatsApp নম্বর'), { target: { value: '+8801711' } })
    const saved = JSON.parse(localStorage.getItem('aura.phonelink.v1') ?? '{}')
    expect(saved.telegramBotToken).toBe('tok-123')
    expect(saved.whatsappNumber).toBe('+8801711')
    expect(screen.getByText('সংযুক্ত নয়')).toBeTruthy()
  })

  it('bounds and sanitises stored settings, recovering from garbage', () => {
    const saved = savePhone({ ...DEFAULT_PHONE, relayUrl: 'x'.repeat(300), whatsappNumber: 'y'.repeat(80) })
    expect(saved.relayUrl.length).toBeLessThanOrEqual(120)
    expect(saved.whatsappNumber.length).toBeLessThanOrEqual(30)
    localStorage.setItem('aura.phonelink.v1', '{bad')
    expect(loadPhone()).toEqual(DEFAULT_PHONE)
    render(<PhoneLinkPanel />)
    fireEvent.click(screen.getByRole('checkbox', { name: /ঘণ্টায় নিজে স্ট্যাটাস কল/ }))
    expect(loadPhone().hourlySelfCall).toBe(true)
    expect(screen.getByText(/কল জানালা: 00:00 – 24:00/)).toBeTruthy()
  })
})
