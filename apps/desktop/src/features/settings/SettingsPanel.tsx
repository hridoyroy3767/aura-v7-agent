import { useEffect, useState, type FormEvent } from 'react'
import { invoke, isTauri } from '@tauri-apps/api/core'
import './settings.css'

type ProviderId = 'gemini' | 'grok'
type ProviderState = Record<ProviderId, boolean | null>
type DraftState = Record<ProviderId, string>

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

export default function SettingsPanel() {
  const inTauri = isTauri()
  const [configured, setConfigured] = useState<ProviderState>(EMPTY_STATUS)
  const [drafts, setDrafts] = useState<DraftState>(EMPTY_DRAFT)
  const [busyProvider, setBusyProvider] = useState<ProviderId | null>(null)
  const [loading, setLoading] = useState(inTauri)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!inTauri) { setLoading(false); return }
    let active = true
    setLoading(true)
    void Promise.all(PROVIDERS.map(async ({ id }) => {
      const value = await invoke<boolean>('provider_key_status', { provider: id })
      return [id, value] as const
    }))
      .then((entries) => {
        if (!active) return
        setConfigured(Object.fromEntries(entries) as ProviderState)
        setError(null)
      })
      .catch(() => {
        if (active) setError('OS credential store-এর provider status পড়া যায়নি।')
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [inTauri])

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
