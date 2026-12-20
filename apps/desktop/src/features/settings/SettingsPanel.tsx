import { useEffect, useState, type FormEvent } from 'react'
import { invoke, isTauri } from '@tauri-apps/api/core'
import './settings.css'

type ProviderId = 'gemini' | 'grok'
type ProviderState = Record<ProviderId, boolean | null>
type DraftState = Record<ProviderId, string>

type PttShortcut = 'Alt+Shift+Space' | 'Ctrl+Alt+Space' | 'Alt+Shift+F9'
const PTT_SHORTCUTS: { value: PttShortcut; label: string }[] = [
  { value: 'Alt+Shift+Space', label: 'Alt + Shift + Space' },
  { value: 'Ctrl+Alt+Space', label: 'Ctrl + Alt + Space' },
  { value: 'Alt+Shift+F9', label: 'Alt + Shift + F9' },
]

const PROVIDERS: { id: ProviderId; name: string; model: string; detail: string; icon: string }[] = [
  {
    id: 'gemini', name: 'Google Gemini', model: 'gemini-3.8-flash',
    detail: 'Text planner startup-এ key পড়ে; Gemini Live পরের session-এ credential store থেকে পড়ে।', icon: 'G',
  },
  {
    id: 'grok', name: 'xAI Grok', model: 'grok-4.7',
    detail: 'টেক্সট পরিকল্পনার বিকল্প provider। Gemini অনুপস্থিত বা ব্যর্থ হলে router পরের provider চেষ্টা করে; key startup-এ পড়ে।', icon: 'X',
  },
]

const EMPTY_STATUS: ProviderState = { gemini: null, grok: null }
const EMPTY_DRAFT: DraftState = { gemini: '', grok: '' }

export default function SettingsPanel({
  onPttShortcutChange,
}: {
  onPttShortcutChange?: (shortcut: PttShortcut | null) => void
} = {}) {
  const inTauri = isTauri()
  const [pttShortcut, setPttShortcut] = useState<PttShortcut | null>(null)
  const [shortcutDraft, setShortcutDraft] = useState('')
  const [companionEnabled, setCompanionEnabled] = useState(false)
  const [pttLoading, setPttLoading] = useState(inTauri)
  const [pttBusy, setPttBusy] = useState(false)
  const [overlayBusy, setOverlayBusy] = useState(false)
  const [pttNotice, setPttNotice] = useState<string | null>(null)
  const [pttError, setPttError] = useState<string | null>(null)
  const [configured, setConfigured] = useState<ProviderState>(EMPTY_STATUS)
  const [drafts, setDrafts] = useState<DraftState>(EMPTY_DRAFT)
  const [busyProvider, setBusyProvider] = useState<ProviderId | null>(null)
  const [loading, setLoading] = useState(inTauri)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [defaultLocation, setDefaultLocation] = useState('Khulna, Bangladesh')
  const [locationDraft, setLocationDraft] = useState('Khulna, Bangladesh')
  const [locationLoading, setLocationLoading] = useState(inTauri)
  const [locationSaving, setLocationSaving] = useState(false)
  const [locationNotice, setLocationNotice] = useState<string | null>(null)
  const [locationError, setLocationError] = useState<string | null>(null)

  useEffect(() => {
    if (!inTauri) { setLoading(false); return }
    let active = true
    setLoading(true)
    void Promise.allSettled(PROVIDERS.map(async ({ id }) => {
      const value = await invoke<boolean>('provider_key_status', { provider: id })
      return [id, value] as const
    }))
      .then((results) => {
        if (!active) return
        const next: ProviderState = { gemini: null, grok: null }
        let failed = false
        for (const result of results) {
          if (result.status === 'fulfilled') {
            const [id, value] = result.value
            next[id] = typeof value === 'boolean' ? value : null
          } else {
            failed = true
          }
        }
        setConfigured(next)
        setError(failed ? 'কিছু provider-এর credential status পড়া যায়নি; অন্য provider-এর অবস্থা আলাদাভাবে দেখানো হয়েছে।' : null)
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [inTauri])

  useEffect(() => {
    if (!inTauri) { setLocationLoading(false); return }
    let active = true
    void invoke<string>('get_default_location')
      .then((value) => {
        if (!active) return
        const safe = typeof value === 'string' && value.trim() ? value.trim() : 'Khulna, Bangladesh'
        setDefaultLocation(safe)
        setLocationDraft(safe)
      })
      .catch(() => { if (active) setLocationError('ডিফল্ট আবহাওয়ার লোকেশন পড়া যায়নি।') })
      .finally(() => { if (active) setLocationLoading(false) })
    return () => { active = false }
  }, [inTauri])

  async function saveDefaultLocation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = locationDraft.trim()
    if (!inTauri || locationSaving || locationLoading || value.length < 2 || value.length > 80) return
    setLocationSaving(true)
    setLocationNotice(null)
    setLocationError(null)
    try {
      const saved = await invoke<string>('set_default_location', { location: value })
      setDefaultLocation(saved)
      setLocationDraft(saved)
      setLocationNotice(`ডিফল্ট আবহাওয়ার লোকেশন ${saved} সংরক্ষণ হয়েছে। পরবর্তী Weather কমান্ডে এটি ব্যবহার হবে।`)
    } catch {
      setLocationError('লোকেশন সংরক্ষণ করা যায়নি। ২–৮০ অক্ষরের একটি বৈধ জায়গার নাম দিন।')
    } finally {
      setLocationSaving(false)
    }
  }

  useEffect(() => {
    if (!inTauri) { setPttLoading(false); return }
    let active = true
    void Promise.all([
      invoke<string | null>('ptt_shortcut_status'),
      invoke<boolean>('companion_overlay_status'),
    ])
      .then(([shortcut, overlay]) => {
        if (!active) return
        const selected = PTT_SHORTCUTS.some((item) => item.value === shortcut) ? shortcut as PttShortcut : null
        setPttShortcut(selected)
        setShortcutDraft(selected ?? '')
        setCompanionEnabled(overlay === true)
        setPttError(null)
      })
      .catch(() => { if (active) setPttError('Desktop shortcut বা character status পড়া যায়নি।') })
      .finally(() => { if (active) setPttLoading(false) })
    return () => { active = false }
  }, [inTauri])

  async function applyPttShortcut(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!inTauri || pttBusy || pttLoading) return
    const next = shortcutDraft ? shortcutDraft as PttShortcut : null
    setPttBusy(true)
    setPttError(null)
    setPttNotice(null)
    try {
      await invoke('configure_ptt_shortcut', { shortcut: next })
      setPttShortcut(next)
      onPttShortcutChange?.(next)
      setPttNotice(next
        ? `${next} এখন AURA খোলা থাকা পর্যন্ত push-to-talk নিয়ন্ত্রণ করবে। Voice session সম্মতি ছাড়া শুরু হবে না।`
        : 'Global push-to-talk বন্ধ করা হয়েছে।')
    } catch {
      setPttError('Global shortcut নিবন্ধন করা যায়নি; OS বা অন্য app-এর shortcut conflict হতে পারে।')
    } finally {
      setPttBusy(false)
    }
  }

  async function toggleCompanion(enabled: boolean) {
    if (!inTauri || overlayBusy) return
    setOverlayBusy(true)
    setPttError(null)
    setPttNotice(null)
    try {
      await invoke('set_companion_overlay', { enabled })
      setCompanionEnabled(enabled)
      setPttNotice(enabled
        ? 'Floating AURA character এই run-এ desktop-এর ওপর থাকবে; বন্ধ করতে এখানে ফিরে আসুন বা overlay-এর × চাপুন।'
        : 'Floating AURA character লুকানো হয়েছে।')
    } catch {
      setPttError('Desktop character overlay দেখানো বা লুকানো যায়নি।')
    } finally {
      setOverlayBusy(false)
    }
  }

  async function saveProvider(event: FormEvent<HTMLFormElement>, provider: ProviderId) {
    event.preventDefault()
    const apiKey = drafts[provider]
    if (!inTauri || apiKey.trim().length < 20 || busyProvider) return
    setBusyProvider(provider)
    setNotice(null)
    setError(null)
    try {
      await invoke('save_provider_api_key', { provider, apiKey })
      setDrafts((current) => ({ ...current, [provider]: '' }))
      setConfigured((current) => ({ ...current, [provider]: true }))
      setNotice(`${PROVIDERS.find((item) => item.id === provider)?.name} key OS credential store-এ রাখা হয়েছে। Text planner-এ নতুন key নিতে AURA বন্ধ করে আবার চালু করুন।`)
    } catch {
      setError('Key সংরক্ষণ করা যায়নি। মানটি যাচাই করে আবার চেষ্টা করুন; key-টি কোনো log-এ লেখা হয় না।')
    } finally {
      setBusyProvider(null)
    }
  }

  async function removeProvider(provider: ProviderId) {
    if (!inTauri || busyProvider) return
    setBusyProvider(provider)
    setNotice(null)
    setError(null)
    try {
      await invoke('remove_provider_api_key', { provider })
      setConfigured((current) => ({ ...current, [provider]: false }))
      setDrafts((current) => ({ ...current, [provider]: '' }))
      setNotice(`${PROVIDERS.find((item) => item.id === provider)?.name} key OS credential store থেকে সরানো হয়েছে। চলমান planner-এ পুরোনো environment শেষ করতে AURA restart করুন।`)
    } catch {
      setError('Credential store থেকে key সরানো যায়নি।')
    } finally {
      setBusyProvider(null)
    }
  }

  return (
    <section className="settings-page" aria-labelledby="settings-title">
      <header className="settings-page-head">
        <div>
          <p className="settings-eyebrow">CONTROL ROOM · AURA</p>
          <h2 id="settings-title">সেটিংস</h2>
          <p>প্রোভাইডার credential ও fallback status নিয়ন্ত্রণ করুন। Secret কখনো আবার পড়ে দেখানো হয় না।</p>
        </div>
        <span className="settings-lock" aria-label="Credential OS-এ encrypted storage-এ রাখা হবে">⌑ OS KEYRING</span>
      </header>

      {!inTauri && (
        <div className="settings-callout" role="status">
          <b>ডেস্কটপ হোস্ট দরকার</b>
          <span>এই browser preview-তে secret input গ্রহণ বা সংরক্ষণ করা হয় না। Settings ব্যবহার করতে packaged AURA desktop app খুলুন।</span>
        </div>
      )}
      {notice && <p className="settings-notice" role="status">{notice}</p>}
      {error && <p className="settings-error" role="alert">{error}</p>}

      <div className="settings-layout">
        <div className="settings-main-column">
          <section className="settings-section" aria-labelledby="ptt-title">
            <div className="settings-section-head">
              <div><span className="settings-kicker">00 / DESKTOP PRESENCE</span><h3 id="ptt-title">Desktop character & push-to-talk</h3></div>
              <span className="settings-small-status" role="status">
                {pttLoading ? 'যাচাই হচ্ছে…' : !inTauri ? 'TAURI DESKTOP ONLY' : pttShortcut ? 'PUSH-TO-TALK ON' : 'SHORTCUT OFF'}
              </span>
            </div>
            {!inTauri && <p className="settings-section-copy">Desktop window, global shortcut ও native overlay এই web-only preview-তে চালু করা যায় না।</p>}
            <form className="ptt-form" onSubmit={(event) => void applyPttShortcut(event)}>
              <label className="persona-setting" htmlFor="ptt-shortcut">Global push-to-talk shortcut</label>
              <select
                id="ptt-shortcut"
                aria-label="Global push-to-talk shortcut"
                value={shortcutDraft}
                onChange={(event) => setShortcutDraft(event.target.value)}
                disabled={!inTauri || pttLoading || pttBusy}
              >
                <option value="">বন্ধ · কোনো global microphone control নয়</option>
                {PTT_SHORTCUTS.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
              </select>
              <p className="persona-description">
                {pttShortcut
                  ? `বর্তমানে ${pttShortcut} নিবন্ধিত। Voice session চললে ধরে রাখলে মাইক খোলে, ছাড়লে মিউট হয়।`
                  : 'শুধু এখানে বেছে নিয়ে প্রয়োগ করলে shortcut নিবন্ধিত হবে।'}
                {' '}Shortcut বর্তমান run-এই থাকে; AURA বন্ধ হলে unregister হয়। এটি session শুরু করে না, background-এ microphone শোনে না।
              </p>
              <button className="btn primary" type="submit" disabled={!inTauri || pttLoading || pttBusy || shortcutDraft === (pttShortcut ?? '')}>
                {pttBusy ? 'প্রয়োগ হচ্ছে…' : shortcutDraft ? pttShortcut ? 'Shortcut বদলান' : 'Push-to-talk চালু করুন' : 'Shortcut বন্ধ করুন'}
              </button>
            </form>
            <label className="companion-toggle">
              <input
                type="checkbox"
                aria-label="Show floating AURA desktop character"
                checked={companionEnabled}
                disabled={!inTauri || pttLoading || overlayBusy}
                onChange={(event) => void toggleCompanion(event.target.checked)}
              />
              <span><b>Show floating AURA desktop character</b><small>Always-on-top animated character. Visible only while AURA is open; enabled only by your choice.</small></span>
            </label>
            {pttNotice && <p className="settings-notice" role="status">{pttNotice}</p>}
            {pttError && <p className="settings-error" role="alert">{pttError}</p>}
          </section>

          <section className="settings-section" aria-labelledby="weather-location-title">
            <div className="settings-section-head">
              <div><span className="settings-kicker">01 / LOCAL CONTEXT</span><h3 id="weather-location-title">আবহাওয়ার ডিফল্ট লোকেশন</h3></div>
              <span className="settings-small-status" role="status">{locationLoading ? 'যাচাই হচ্ছে…' : defaultLocation}</span>
            </div>
            <p className="settings-section-copy">তুমি শুধু “আজকের আবহাওয়া বলো” বললে AURA এই জায়গার লাইভ আবহাওয়া দেখবে। নির্দিষ্ট শহর বললে সেই অনুরোধে সেটিই ব্যবহার হবে।</p>
            <form className="ptt-form" onSubmit={(event) => void saveDefaultLocation(event)}>
              <label className="persona-setting" htmlFor="aura-default-location">শহর / এলাকা</label>
              <input id="aura-default-location" aria-label="ডিফল্ট আবহাওয়ার লোকেশন" value={locationDraft}
                maxLength={80} onChange={(event) => setLocationDraft(event.target.value)}
                placeholder="যেমন: Khulna, Bangladesh" disabled={!inTauri || locationLoading || locationSaving} />
              <p className="persona-description">ডিফল্ট: Khulna, Bangladesh। API থেকে পাওয়া পর্যবেক্ষণের সময় এবং উৎস AURA উত্তরে দেখাবে; সংযোগ ব্যর্থ হলে অনুমান করে আবহাওয়া বলবে না।</p>
              <button className="btn primary" type="submit" disabled={!inTauri || locationLoading || locationSaving || locationDraft.trim().length < 2 || locationDraft.trim().length > 80 || locationDraft.trim() === defaultLocation}>
                {locationSaving ? 'সংরক্ষণ হচ্ছে…' : 'লোকেশন সংরক্ষণ'}
              </button>
            </form>
            {locationNotice && <p className="settings-notice" role="status">{locationNotice}</p>}
            {locationError && <p className="settings-error" role="alert">{locationError}</p>}
          </section>

          <section className="settings-section" aria-labelledby="providers-title">
            <div className="settings-section-head">
              <div><span className="settings-kicker">01 / CONNECTIVITY</span><h3 id="providers-title">AI providers</h3></div>
              <span className="settings-small-status" role="status">
                {loading ? 'যাচাই হচ্ছে…' : inTauri ? `${Object.values(configured).filter(Boolean).length} / 2 KEYRING` : 'DESKTOP KEYRING ONLY'}
              </span>
            </div>
            <div className="provider-grid">
              {PROVIDERS.map((provider) => {
                const ready = configured[provider.id] === true
                const isBusy = busyProvider === provider.id
                return (
                  <article className="provider-card" key={provider.id} aria-label={`${provider.name} provider`}>
                    <div className="provider-card-head">
                      <span className={`provider-mark provider-${provider.id}`} aria-hidden>{provider.icon}</span>
                      <div className="provider-title"><h4>{provider.name}</h4><span>{provider.model}</span></div>
                      <span className={`provider-state ${ready ? 'is-ready' : configured[provider.id] === false ? 'is-off' : ''}`}>
                        {loading ? '…' : ready ? 'সংরক্ষিত' : configured[provider.id] === false ? 'সেট করা নেই' : 'অজানা'}
                      </span>
                    </div>
                    <p className="provider-detail">{provider.detail}</p>
                    <form className="provider-form" onSubmit={(event) => void saveProvider(event, provider.id)}>
                      <label htmlFor={`${provider.id}-api-key`}>API key</label>
                      <input
                        id={`${provider.id}-api-key`}
                        aria-label={`${provider.name} API key`}
                        type="password"
                        autoComplete="new-password"
                        spellCheck={false}
                        maxLength={512}
                        value={drafts[provider.id]}
                        onChange={(event) => setDrafts((current) => ({ ...current, [provider.id]: event.target.value }))}
                        placeholder={ready ? 'নতুন key দিলে পুরোনোটি বদলাবে' : 'Key লিখুন'}
                        disabled={!inTauri || isBusy}
                      />
                      <div className="provider-actions">
                        <button className="btn primary" type="submit"
                          disabled={!inTauri || isBusy || drafts[provider.id].trim().length < 20}>
                          {isBusy ? 'কাজ হচ্ছে…' : ready ? 'Key বদলান' : 'নিরাপদে সংরক্ষণ'}
                        </button>
                        {ready && <button className="btn ghost" type="button" disabled={!inTauri || isBusy}
                          onClick={() => void removeProvider(provider.id)}>Key সরান</button>}
                      </div>
                    </form>
                    <p className="provider-footnote">Key OS credential store-এ থাকে; UI-তে ফেরত পড়া হয় না।</p>
                  </article>
                )
              })}
            </div>
          </section>

        </div>

        <aside className="settings-aside">
          <div className="settings-orbit" aria-hidden><span /><i /><b /></div>
          <span className="settings-kicker">LOCAL-FIRST BY DESIGN</span>
          <h3>তোমার key, তোমার ডিভাইসে</h3>
          <p>Secret OS credential store-এ রাখা হয়। এখানে status মানে key store-এ আছে—provider-এর API call এখনো যাচাই নয়; key কোনো UI response বা log-এ ফেরত আসে না।</p>
          <ul>
            <li>Gemini আগে, Grok fallback</li>
            <li>Key বদলানো বা সরানোর নিয়ন্ত্রণ তোমার</li>
            <li>Text planner-এ key refresh করতে AURA restart লাগে</li>
          </ul>
        </aside>
      </div>
    </section>
  )
}
