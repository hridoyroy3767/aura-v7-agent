import { afterEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import BusinessPanel from './BusinessPanel'

afterEach(() => localStorage.clear())

describe('business counter', () => {
  it('records calls, udhaar and orders in local storage with live totals', () => {
    render(<BusinessPanel />)

    // udhaar
    fireEvent.click(screen.getByRole('tab', { name: /উদ্দার/ }))
    fireEvent.change(screen.getByPlaceholderText('কাস্টমারের নাম'), { target: { value: 'রহিম' } })
    fireEvent.change(screen.getByPlaceholderText('টাকা'), { target: { value: '250' } })
    fireEvent.click(screen.getByRole('button', { name: 'খাতায় লেখো' }))
    expect(screen.getAllByText('৳ ২৫০')).toHaveLength(2) // stat total + ledger row

    // order
    fireEvent.click(screen.getByRole('tab', { name: /অর্ডার/ }))
    fireEvent.change(screen.getByPlaceholderText('কাস্টমার'), { target: { value: 'করিম' } })
    fireEvent.change(screen.getByPlaceholderText('কী লাগবে'), { target: { value: 'চিনি ১ কেজি' } })
    fireEvent.click(screen.getByRole('button', { name: 'অর্ডার নাও' }))
    expect(screen.getByText('চিনি ১ কেজি × ১')).toBeTruthy()

    // call log
    fireEvent.click(screen.getByRole('tab', { name: /কল লগ/ }))
    fireEvent.change(screen.getByPlaceholderText('নম্বর'), { target: { value: '01711111111' } })
    fireEvent.click(screen.getByRole('button', { name: 'কল যোগ করো' }))
    expect(screen.getAllByText('01711111111').length).toBeGreaterThan(0)

    const saved = JSON.parse(localStorage.getItem('aura.business.v1') ?? '{}')
    expect(saved.udhaar).toHaveLength(1)
    expect(saved.orders).toHaveLength(1)
    expect(saved.calls).toHaveLength(1)
  })

  it('settles udhaar and keeps the ledger honest', () => {
    render(<BusinessPanel />)
    fireEvent.click(screen.getByRole('tab', { name: /উদ্দার/ }))
    fireEvent.change(screen.getByPlaceholderText('কাস্টমারের নাম'), { target: { value: 'সালাম' } })
    fireEvent.change(screen.getByPlaceholderText('টাকা'), { target: { value: '100' } })
    fireEvent.click(screen.getByRole('button', { name: 'খাতায় লেখো' }))
    fireEvent.click(screen.getByRole('button', { name: 'পরিশোধ হলো' }))
    expect(screen.getByText(/পরিশোধিত/)).toBeTruthy()
    const saved = JSON.parse(localStorage.getItem('aura.business.v1') ?? '{}')
    expect(saved.udhaar[0].settled).toBe(true)
  })

  it('recovers from corrupted ledger storage', () => {
    localStorage.setItem('aura.business.v1', '{oops')
    render(<BusinessPanel />)
    expect(screen.getByText('এখনো কোনো কল নেই।')).toBeTruthy()
    fireEvent.click(screen.getByRole('tab', { name: /উদ্দার/ }))
    expect(screen.getByText('খাতা খালি।')).toBeTruthy()
  })
})
