/**
 * Phone Link — connectivity hub (Maya-style).
 *
 * Shows the pairing channel status honestly: nothing here dials a call or
 * syncs a phone by itself. The relay/QR values are configuration the user
 * copies into their phone companion; a real GSM board or WhatsApp line must
 * be attached before calls can flow.
 */
import { useState } from 'react'
import './phone.css'

export interface PhoneLinkSettings {
  relayUrl: string
  pairingCode: string
  telegramBotToken: string
  whatsappNumber: string
  hourlySelfCall: boolean
  callWindowStart: string
  callWindowEnd: string
}

export const PHONE_KEY = 'aura.phonelink.v1'
export const DEFAULT_PHONE: PhoneLinkSettings = {
  relayUrl: 'https://sync.aura.local', pairingCode: '', telegramBotToken: '', whatsappNumber: '',
  hourlySelfCall: false, callWindowStart: '00:00', callWindowEnd: '24:00',
}

export function loadPhone(): PhoneLinkSettings {
  try {
    const raw = localStorage.getItem(PHONE_KEY)
    if (!raw) return { ...DEFAULT_PHONE }
    const parsed = JSON.parse(raw) as Record<string, unknown>
    return {
      relayUrl: typeof parsed.relayUrl === 'string' && parsed.relayUrl.trim() ? parsed.relayUrl.slice(0, 120) : DEFAULT_PHONE.relayUrl,
      pairingCode: typeof parsed.pairingCode === 'string' ? parsed.pairingCode.slice(0, 24) : '',
      telegramBotToken: typeof parsed.telegramBotToken === 'string' ? parsed.telegramBotToken.slice(0, 120) : '',
      whatsappNumber: typeof parsed.whatsappNumber === 'string' ? parsed.whatsappNumber.slice(0, 30) : '',
      hourlySelfCall: parsed.hourlySelfCall === true,
      callWindowStart: typeof parsed.callWindowStart === 'string' ? parsed.callWindowStart.slice(0, 5) : '00:00',
      callWindowEnd: typeof parsed.callWindowEnd === 'string' ? parsed.callWindowEnd.slice(0, 5) : '24:00',
    }
  } catch {
    return { ...DEFAULT_PHONE }
  }
}

export function savePhone(settings: PhoneLinkSettings): PhoneLinkSettings {
  const clean = { ...DEFAULT_PHONE, ...settings }
  clean.relayUrl = clean.relayUrl.slice(0, 120)
  clean.pairingCode = clean.pairingCode.slice(0, 24)
  clean.telegramBotToken = clean.telegramBotToken.slice(0, 120)
  clean.whatsappNumber = clean.whatsappNumber.slice(0, 30)
  try { localStorage.setItem(PHONE_KEY, JSON.stringify(clean)) } catch { /* local only */ }
  return clean
}

function newCode() {
  return Math.random().toString(36).slice(2, 6).toUpperCase() + '-' + Math.random().toString(36).slice(2, 6).toUpperCase()
}

export default function PhoneLinkPanel() {
  const [settings, setSettings] = useState<PhoneLinkSettings>(() => loadPhone())
  const [saved, setSaved] = useState(false)

  function update(next: Partial<PhoneLinkSettings>) {
    setSettings((current) => savePhone({ ...current, ...next }))
    setSaved(true)
    window.setTimeout(() => setSaved(false), 1800)
  }

  return (
    <section className="phone" aria-labelledby="phone-title">
      <header className="phone-head">
        <div>
          <p className="phone-eyebrow">PHONE LINK · AURA</p>
          <h2 id="phone-title">ফোন লিংক ও কানেক্টিভিটি</h2>
          <p>ফোন পেয়ারিং, GSM বোর্ড ও মেসেজিং চ্যানেলের কনফিগারেশন। এখান থেকে কোনো কল বা বার্তা নিজে থেকে যায় না।</p>
        </div>
        {saved && <span className="phone-saved" role="status">সংরক্ষিত ✓</span>}
      </header>

      <div className="phone-grid">
        <article className="phone-card" aria-label="PC-ফোন পেয়ারিং">
          <h3>📱 PC ↔ ফোন পেয়ারিং</h3>
          <div className="phone-qr" aria-label="পেয়ারিং QR (নমুনা)">
            {[...Array(49)].map((_, i) => (
              <i key={i} className={(i * 7 + 3) % 5 < 2 ? 'on' : ''} aria-hidden />
            ))}
          </div>
          <label className="phone-field">
            <span>Relay URL</span>
            <input value={settings.relayUrl} maxLength={120} onChange={(e) => update({ relayUrl: e.target.value })} />
          </label>
          <label className="phone-field">
            <span>পেয়ারিং কোড</span>
            <div className="phone-code-row">
              <input value={settings.pairingCode} maxLength={24} readOnly placeholder="কোড বানাও"
                aria-label="পেয়ারিং কোড" />
              <button className="btn ghost" type="button" onClick={() => update({ pairingCode: newCode() })}>নতুন কোড</button>
            </div>
          </label>
        </article>

        <article className="phone-card" aria-label="GSM বোর্ড">
          <h3>📞 GSM ফোন-লাইন বোর্ড</h3>
          <p className="phone-status"><i className="phone-dot off" />সংযুক্ত নয়</p>
          <p className="phone-note">
            দোকানের ফোন বা আউটগোয়িং কলের জন্য GSM হার্ডওয়্যার বোর্ড (SIM সহ) USB-তে লাগাতে হবে।
            বোর্ড ছাড়া AURA কল দিতে পারবে না — ব্যবসায়িক রিসেপশনিস্ট মোড সেটিংসে আছে।
          </p>
          <ul className="phone-checklist">
            <li>GSM বোর্ড USB সংযোগ</li>
            <li>SIM সক্রিয় ও ব্যালান্স আছে</li>
            <li>কল রেকর্ডিং-সম্মতি ঠিক করা</li>
          </ul>
        </article>

        <article className="phone-card" aria-label="মেসেজিং চ্যানেল">
          <h3>✉ মেসেজিং চ্যানেল</h3>
          <label className="phone-field">
            <span>Telegram bot token</span>
            <input type="password" autoComplete="off" value={settings.telegramBotToken} maxLength={120}
              placeholder="স্থানীয়ভাবে সংরক্ষিত" onChange={(e) => update({ telegramBotToken: e.target.value })} />
          </label>
          <label className="phone-field">
            <span>WhatsApp নম্বর</span>
            <input value={settings.whatsappNumber} maxLength={30} placeholder="যেমন: +8801…"
              onChange={(e) => update({ whatsappNumber: e.target.value })} />
          </label>
          <p className="phone-note">Token কেবল এই ডিভাইসে থাকে; বার্তা পাঠানোর আগে policy approval লাগে।</p>
        </article>

        <article className="phone-card" aria-label="সেলফ-কল">
          <h3>⏰ আওয়ারলি সেলফ-কল</h3>
          <label className="phone-toggle">
            <input type="checkbox" checked={settings.hourlySelfCall}
              onChange={(e) => update({ hourlySelfCall: e.target.checked })} />
            <span>ঘণ্টায় নিজে স্ট্যাটাস কল (সেটআপের পরে সক্রিয়)</span>
          </label>
          <div className="phone-window">
            <label className="phone-field"><span>শুরু</span>
              <input value={settings.callWindowStart} maxLength={5} onChange={(e) => update({ callWindowStart: e.target.value })} /></label>
            <label className="phone-field"><span>শেষ</span>
              <input value={settings.callWindowEnd} maxLength={5} onChange={(e) => update({ callWindowEnd: e.target.value })} /></label>
          </div>
          <p className="phone-note">কল জানালা: {settings.callWindowStart} – {settings.callWindowEnd}। বোর্ড সংযুক্ত না থাকলে শুধু অ্যাপে রিমাইন্ডার দেখাবে।</p>
        </article>
      </div>
    </section>
  )
}
