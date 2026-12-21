/**
 * Business Mode — the Maya-style shop counter.
 *
 * Call log, udhaar khata and orders live in this device's local storage
 * (aura.business.v1). Nothing syncs anywhere and no phone call is placed by
 * this panel; it is a ledger + shortcut board.
 */
import { useMemo, useState, type FormEvent } from 'react'
import './business.css'

export interface CallEntry { id: string; name: string; number: string; direction: 'incoming' | 'outgoing' | 'missed'; at: number; note: string }
export interface UdhaarEntry { id: string; name: string; amount: number; at: number; settled: boolean; settledAt?: number }
export interface OrderEntry { id: string; customer: string; item: string; quantity: number; at: number; done: boolean }

export interface BusinessState {
  shopName: string
  shopPhone: string
  calls: CallEntry[]
  udhaar: UdhaarEntry[]
  orders: OrderEntry[]
}

export const BUSINESS_KEY = 'aura.business.v1'
export const EMPTY_BUSINESS: BusinessState = { shopName: '', shopPhone: '', calls: [], udhaar: [], orders: [] }

export function loadBusiness(): BusinessState {
  try {
    const raw = localStorage.getItem(BUSINESS_KEY)
    if (!raw) return { ...EMPTY_BUSINESS, calls: [], udhaar: [], orders: [] }
    const parsed = JSON.parse(raw) as Partial<BusinessState>
    return {
      shopName: typeof parsed.shopName === 'string' ? parsed.shopName.slice(0, 60) : '',
      shopPhone: typeof parsed.shopPhone === 'string' ? parsed.shopPhone.slice(0, 30) : '',
      calls: Array.isArray(parsed.calls) ? parsed.calls.slice(0, 200) : [],
      udhaar: Array.isArray(parsed.udhaar) ? parsed.udhaar.slice(0, 200) : [],
      orders: Array.isArray(parsed.orders) ? parsed.orders.slice(0, 200) : [],
    }
  } catch {
    return { ...EMPTY_BUSINESS, calls: [], udhaar: [], orders: [] }
  }
}

export function saveBusiness(state: BusinessState): BusinessState {
  const clean = loadBusinessClean(state)
  try { localStorage.setItem(BUSINESS_KEY, JSON.stringify(clean)) } catch { /* in-memory only */ }
  return clean
}

function loadBusinessClean(state: BusinessState): BusinessState {
  return {
    shopName: state.shopName.slice(0, 60),
    shopPhone: state.shopPhone.slice(0, 30),
    calls: state.calls.slice(0, 200),
    udhaar: state.udhaar.slice(0, 200),
    orders: state.orders.slice(0, 200),
  }
}

const uid = () => `${Date.now().toString(36)}-${Math.random().toString(16).slice(2, 8)}`
const bn = (n: number) => String(n).replace(/[0-9]/g, (d) => '০১২৩৪৫৬৭৮৯'.charAt(Number(d)))
const timeLabel = (at: number) => new Intl.DateTimeFormat('bn-BD', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }).format(new Date(at))

type BizTab = 'calls' | 'udhaar' | 'orders'

export default function BusinessPanel() {
  const [state, setState] = useState<BusinessState>(() => loadBusiness())
  const [tab, setTab] = useState<BizTab>('calls')
  const [callName, setCallName] = useState('')
  const [callNumber, setCallNumber] = useState('')
  const [callDirection, setCallDirection] = useState<CallEntry['direction']>('incoming')
  const [udhaarName, setUdhaarName] = useState('')
  const [udhaarAmount, setUdhaarAmount] = useState('')
  const [orderCustomer, setOrderCustomer] = useState('')
  const [orderItem, setOrderItem] = useState('')
  const [orderQty, setOrderQty] = useState('1')

  function commit(next: BusinessState) { setState(saveBusiness(next)) }

  const due = useMemo(() => state.udhaar.filter((u) => !u.settled).reduce((sum, u) => sum + u.amount, 0), [state.udhaar])
  const pendingOrders = state.orders.filter((o) => !o.done).length

  function addCall(event: FormEvent) {
    event.preventDefault()
    if (!callNumber.trim()) return
    commit({
      ...state,
      calls: [{
        id: uid(), name: callName.trim().slice(0, 40), number: callNumber.trim().slice(0, 30),
        direction: callDirection, at: Date.now(), note: '',
      }, ...state.calls],
    })
    setCallName(''); setCallNumber('')
  }

  function addUdhaar(event: FormEvent) {
    event.preventDefault()
    const amount = Number(udhaarAmount)
    if (!udhaarName.trim() || !Number.isFinite(amount) || amount <= 0) return
    commit({
      ...state,
      udhaar: [{ id: uid(), name: udhaarName.trim().slice(0, 40), amount: Math.round(amount), at: Date.now(), settled: false }, ...state.udhaar],
    })
    setUdhaarName(''); setUdhaarAmount('')
  }

  function addOrder(event: FormEvent) {
    event.preventDefault()
    const quantity = Math.max(1, Math.min(999, Number(orderQty) || 1))
    if (!orderCustomer.trim() || !orderItem.trim()) return
    commit({
      ...state,
      orders: [{
        id: uid(), customer: orderCustomer.trim().slice(0, 40), item: orderItem.trim().slice(0, 60),
        quantity, at: Date.now(), done: false,
      }, ...state.orders],
    })
    setOrderCustomer(''); setOrderItem(''); setOrderQty('1')
  }

  return (
    <section className="biz" aria-labelledby="biz-title">
      <header className="biz-head">
        <div>
          <p className="biz-eyebrow">BUSINESS MODE · AURA</p>
          <h2 id="biz-title">বিজনেস কাউন্টার</h2>
          <p>কল, উদ্দার ও অর্ডারের হিসাব — শুধু এই ডিভাইসে সংরক্ষিত। কোনো অটো-কল বা বার্তা এখান থেকে যায় না।</p>
        </div>
        <div className="biz-shop">
          <input aria-label="দোকানের নাম" placeholder="দোকানের নাম" maxLength={60} value={state.shopName}
            onChange={(e) => commit({ ...state, shopName: e.target.value })} />
          <input aria-label="দোকানের ফোন" placeholder="ফোন নম্বর" maxLength={30} value={state.shopPhone}
            onChange={(e) => commit({ ...state, shopPhone: e.target.value })} />
        </div>
      </header>

      <div className="biz-stats" role="status">
        <div className="biz-stat"><span>বাকি উদ্দার</span><b>৳ {bn(due)}</b></div>
        <div className="biz-stat"><span>মোট কল</span><b>{bn(state.calls.length)}</b></div>
        <div className="biz-stat"><span>অপেক্ষমাণ অর্ডার</span><b>{bn(pendingOrders)}</b></div>
      </div>

      <div className="biz-tabs" role="tablist" aria-label="বিজনেস ভিউ">
        <button role="tab" aria-selected={tab === 'calls'} className={tab === 'calls' ? 'active' : ''} onClick={() => setTab('calls')}>📞 কল লগ</button>
        <button role="tab" aria-selected={tab === 'udhaar'} className={tab === 'udhaar' ? 'active' : ''} onClick={() => setTab('udhaar')}>📒 উদ্দার খাতা</button>
        <button role="tab" aria-selected={tab === 'orders'} className={tab === 'orders' ? 'active' : ''} onClick={() => setTab('orders')}>📦 অর্ডার</button>
      </div>

      {tab === 'calls' && (
        <div className="biz-panel" role="tabpanel" aria-label="কল লগ">
          <form className="biz-form" onSubmit={addCall}>
            <input aria-label="কলের নাম" placeholder="নাম" maxLength={40} value={callName} onChange={(e) => setCallName(e.target.value)} />
            <input aria-label="কলের নম্বর" placeholder="নম্বর" maxLength={30} value={callNumber} onChange={(e) => setCallNumber(e.target.value)} />
            <select aria-label="কলের ধরন" value={callDirection} onChange={(e) => setCallDirection(e.target.value as CallEntry['direction'])}>
              <option value="incoming">ইনকামিং</option>
              <option value="outgoing">আউটগোয়িং</option>
              <option value="missed">মিসড</option>
            </select>
            <button className="btn primary" type="submit" disabled={!callNumber.trim()}>কল যোগ করো</button>
          </form>
          {state.calls.length === 0 ? <p className="biz-empty">এখনো কোনো কল নেই।</p> : (
            <ul className="biz-list">
              {state.calls.map((call) => (
                <li key={call.id}>
                  <i className={`biz-dir ${call.direction}`} aria-hidden />
                  <b>{call.name || call.number}</b>
                  <span>{call.number}</span>
                  <small>{timeLabel(call.at)}</small>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {tab === 'udhaar' && (
        <div className="biz-panel" role="tabpanel" aria-label="উদ্দার খাতা">
          <form className="biz-form" onSubmit={addUdhaar}>
            <input aria-label="উদ্দারের নাম" placeholder="কাস্টমারের নাম" maxLength={40} value={udhaarName} onChange={(e) => setUdhaarName(e.target.value)} />
            <input aria-label="উদ্দারের টাকা" placeholder="টাকা" inputMode="numeric" value={udhaarAmount} onChange={(e) => setUdhaarAmount(e.target.value)} />
            <button className="btn primary" type="submit" disabled={!udhaarName.trim() || !(Number(udhaarAmount) > 0)}>খাতায় লেখো</button>
          </form>
          {state.udhaar.length === 0 ? <p className="biz-empty">খাতা খালি।</p> : (
            <ul className="biz-list">
              {state.udhaar.map((entry) => (
                <li key={entry.id} className={entry.settled ? 'settled' : ''}>
                  <b>{entry.name}</b>
                  <span>৳ {bn(entry.amount)}</span>
                  <small>{entry.settled ? `পরিশোধিত ${entry.settledAt ? timeLabel(entry.settledAt) : ''}` : timeLabel(entry.at)}</small>
                  {!entry.settled && (
                    <button className="btn ghost tiny" type="button" onClick={() => commit({
                      ...state,
                      udhaar: state.udhaar.map((u) => (u.id === entry.id ? { ...u, settled: true, settledAt: Date.now() } : u)),
                    })}>পরিশোধ হলো</button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {tab === 'orders' && (
        <div className="biz-panel" role="tabpanel" aria-label="অর্ডার">
          <form className="biz-form" onSubmit={addOrder}>
            <input aria-label="অর্ডারের কাস্টমার" placeholder="কাস্টমার" maxLength={40} value={orderCustomer} onChange={(e) => setOrderCustomer(e.target.value)} />
            <input aria-label="অর্ডারের মাল" placeholder="কী লাগবে" maxLength={60} value={orderItem} onChange={(e) => setOrderItem(e.target.value)} />
            <input aria-label="অর্ডারের পরিমাণ" placeholder="পরিমাণ" inputMode="numeric" value={orderQty} onChange={(e) => setOrderQty(e.target.value)} />
            <button className="btn primary" type="submit" disabled={!orderCustomer.trim() || !orderItem.trim()}>অর্ডার নাও</button>
          </form>
          {state.orders.length === 0 ? <p className="biz-empty">কোনো অর্ডার নেই।</p> : (
            <ul className="biz-list">
              {state.orders.map((order) => (
                <li key={order.id} className={order.done ? 'settled' : ''}>
                  <b>{order.customer}</b>
                  <span>{order.item} × {bn(order.quantity)}</span>
                  <small>{timeLabel(order.at)}</small>
                  <button className="btn ghost tiny" type="button" onClick={() => commit({
                    ...state,
                    orders: state.orders.map((o) => (o.id === order.id ? { ...o, done: !o.done } : o)),
                  })}>{order.done ? 'ফিরাও' : 'হয়ে গেছে'}</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  )
}
