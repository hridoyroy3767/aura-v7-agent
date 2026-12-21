/**
 * Maya-style settings — nine tabs: রূপ, সাধারণ, সচেতনতা, গ্রাফিক্স, অ্যাকাউন্ট,
 * ভয়েস, এআই, টুল, উন্নত। Local knobs persist through one bounded store
 * (aura.settings.v1); provider secrets never touch it — they still go to the
 * OS credential store through the desktop host, and are never read back.
 */
import { useEffect, useState, type FormEvent } from 'react'
import { invoke, isTauri } from '@tauri-apps/api/core'
import PersonaStudio from '../persona/PersonaStudio'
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
    detail: 'Text planner startup-এ key পড়ে; Gemini Live voice session পরের session-এ credential store থেকে পড়ে।', icon: 'G',
  },
  {
    id: 'grok', name: 'xAI Grok', model: 'grok-4.7',
    detail: 'টেক্সট পরিকল্পনার বিকল্প provider। Gemini অনুপস্থিত বা ব্যর্থ হলে router পরের provider চেষ্টা করে।', icon: 'X',
  },
]

/* ---------------- bounded local settings store ---------------- */

export interface AuraSettings {
  bossName: string
  agentName: string
  uiLanguage: string
  autoStart: boolean
  whatsappNumber: string
  awareness: { cameraWatch: boolean; appWatch: boolean; selfCall: boolean; moodCheck: boolean; cameraIntervalMin: number }
  graphics: { hud: 'low' | 'medium' | 'high' | 'ultra'; fps: number; animations: boolean; ambientSound: boolean }
  account: { owner: string; plan: string; licenseKey: string; deviceId: string }
  voice: { mic: string; speaker: string; gain: number; wakeWord: string; echoGuardTail: number; interruptMs: number }
  ai: { stt: string; llm: string; tts: string; whisperModel: string }
  tools: { businessMode: boolean; codingEngine: string; screenSnapShortcut: string }
  advanced: { memoryMaxContext: number; syncIntervalSec: number; serverPort: number }
}

export const SETTINGS_KEY = 'aura.settings.v1'
export const DEFAULT_SETTINGS: AuraSettings = {
  bossName: '', agentName: 'AURA', uiLanguage: 'বাংলা', autoStart: true, whatsappNumber: '',
  awareness: { cameraWatch: false, appWatch: false, selfCall: false, moodCheck: true, cameraIntervalMin: 6 },
  graphics: { hud: 'high', fps: 60, animations: true, ambientSound: false },
  account: { owner: '', plan: 'AURA Pro', licenseKey: '', deviceId: '' },
  voice: { mic: 'সিস্টেম ডিফল্ট', speaker: 'সিস্টেম ডিফল্ট', gain: 3, wakeWord: 'hey aura', echoGuardTail: 1.6, interruptMs: 350 },
  ai: { stt: 'whisper-local', llm: 'gemini', tts: 'built-in', whisperModel: 'base' },
  tools: { businessMode: true, codingEngine: 'aura-coder', screenSnapShortcut: 'Ctrl+Alt+X' },
  advanced: { memoryMaxContext: 24, syncIntervalSec: 15, serverPort: 7070 },
}

const str = (value: unknown, fallback: string, max = 60) =>
  typeof value === 'string' && value.trim() ? value.trim().slice(0, max) : fallback
const num = (value: unknown, fallback: number, min: number, max: number) =>
  typeof value === 'number' && Number.isFinite(value) ? Math.min(max, Math.max(min, value)) : fallback
const bool = (value: unknown, fallback: boolean) => (typeof value === 'boolean' ? value : fallback)
const oneOf = <T extends string>(value: unknown, options: readonly T[], fallback: T) =>
  typeof value === 'string' && (options as readonly string[]).includes(value) ? value as T : fallback

export function loadSettings(): AuraSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY)
    if (!raw) return structuredCloneSafe(DEFAULT_SETTINGS)
    return sanitizeSettings(JSON.parse(raw) as Record<string, unknown>)
  } catch {
    return structuredCloneSafe(DEFAULT_SETTINGS)
  }
}

function sanitizeSettings(p: Record<string, unknown>): AuraSettings {
  const aw = (p.awareness ?? {}) as Record<string, unknown>
  const gr = (p.graphics ?? {}) as Record<string, unknown>
  const ac = (p.account ?? {}) as Record<string, unknown>
  const vo = (p.voice ?? {}) as Record<string, unknown>
  const ai = (p.ai ?? {}) as Record<string, unknown>
  const to = (p.tools ?? {}) as Record<string, unknown>
  const ad = (p.advanced ?? {}) as Record<string, unknown>
  return {
    bossName: str(p.bossName, '', 40), agentName: str(p.agentName, 'AURA', 40),
    uiLanguage: str(p.uiLanguage, 'বাংলা', 30), autoStart: bool(p.autoStart, true),
    whatsappNumber: str(p.whatsappNumber, '', 30),
    awareness: {
      cameraWatch: bool(aw.cameraWatch, false), appWatch: bool(aw.appWatch, false),
      selfCall: bool(aw.selfCall, false), moodCheck: bool(aw.moodCheck, true),
      cameraIntervalMin: num(aw.cameraIntervalMin, 6, 1, 120),
    },
    graphics: {
      hud: oneOf(gr.hud, ['low', 'medium', 'high', 'ultra'] as const, 'high'),
      fps: num(gr.fps, 60, 12, 60), animations: bool(gr.animations, true), ambientSound: bool(gr.ambientSound, false),
    },
    account: {
      owner: str(ac.owner, '', 40), plan: str(ac.plan, 'AURA Pro', 40),
      licenseKey: str(ac.licenseKey, '', 40), deviceId: str(ac.deviceId, '', 40),
    },
    voice: {
      mic: str(vo.mic, 'সিস্টেম ডিফল্ট', 60), speaker: str(vo.speaker, 'সিস্টেম ডিফল্ট', 60),
      gain: num(vo.gain, 3, 0, 10), wakeWord: str(vo.wakeWord, 'hey aura', 30),
      echoGuardTail: num(vo.echoGuardTail, 1.6, 0, 5), interruptMs: num(vo.interruptMs, 350, 100, 1500),
    },
    ai: {
      stt: oneOf(ai.stt, ['whisper-local', 'gemini-live', 'system'] as const, 'whisper-local'),
      llm: oneOf(ai.llm, ['gemini', 'grok', 'ollama-local'] as const, 'gemini'),
      tts: oneOf(ai.tts, ['built-in', 'gemini', 'elevenlabs'] as const, 'built-in'),
      whisperModel: oneOf(ai.whisperModel, ['tiny', 'base', 'small', 'medium'] as const, 'base'),
    },
    tools: {
      businessMode: bool(to.businessMode, true),
      codingEngine: str(to.codingEngine, 'aura-coder', 40),
      screenSnapShortcut: str(to.screenSnapShortcut, 'Ctrl+Alt+X', 40),
    },
    advanced: {
      memoryMaxContext: num(ad.memoryMaxContext, 24, 4, 100),
      syncIntervalSec: num(ad.syncIntervalSec, 15, 5, 300),
      serverPort: num(ad.serverPort, 7070, 1024, 65535),
    },
  }
}

function structuredCloneSafe(value: AuraSettings): AuraSettings {
  return JSON.parse(JSON.stringify(value)) as AuraSettings
}

export function saveSettings(value: AuraSettings): AuraSettings {
  const clean = sanitizeSettings(value as unknown as Record<string, unknown>)
  try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(clean)) } catch { /* in-memory only */ }
  return clean
}

type TabId = 'persona' | 'general' | 'awareness' | 'graphics' | 'account' | 'voice' | 'ai' | 'tools' | 'advanced'

const TABS: { id: TabId; label: string; icon: string }[] = [
  { id: 'persona', label: 'রূপ', icon: '🎭' },
  { id: 'general', label: 'সাধারণ', icon: '⚙' },
  { id: 'awareness', label: 'সচেতনতা', icon: '👀' },
  { id: 'graphics', label: 'গ্রাফিক্স', icon: '🎨' },
  { id: 'account', label: 'অ্যাকাউন্ট', icon: '👤' },
  { id: 'voice', label: 'ভয়েস', icon: '🎙' },
  { id: 'ai', label: 'এআই', icon: '🧠' },
  { id: 'tools', label: 'টুল', icon: '🧰' },
  { id: 'advanced', label: 'উন্নত', icon: '🧪' },
]

const EMPTY_STATUS: ProviderState = { gemini: null, grok: null }
const EMPTY_DRAFT: DraftState = { gemini: '', grok: '' }

export default function SettingsPanel({ onPttShortcutChange }: {
  onPttShortcutChange?: (shortcut: PttShortcut | null) => void
} = {}) {
  const inTauri = isTauri()
  const [tab, setTab] = useState<TabId>('persona')
  const [settings, setSettings] = useState<AuraSettings>(() => loadSettings())
  const [savedTick, setSavedTick] = useState(0)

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

  function update<K extends keyof AuraSettings>(key: K, value: AuraSettings[K]) {
    setSettings((current) => {
      const next = saveSettings({ ...current, [key]: value })
      setSavedTick((tick) => tick + 1)
      return next
    })
  }

  useEffect(() => {
    if (!savedTick) return
    const timer = window.setTimeout(() => setSavedTick(0), 2200)
    return () => window.clearTimeout(timer)
  }, [savedTick])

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
      .catch(() => { if (active) setLocationError('ডিফল্ট আবহাওয়ার লোকেশন পড়া যায়নি।') })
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
      setLocationNotice(`ডিফল্ট আবহাওয়ার লোকেশন ${saved} সংরক্ষণ হয়েছে। পরবর্তী Weather কমান্ডে এটি ব্যবহার হবে।`)
    } catch {
      setLocationError('লোকেশন সংরক্ষণ করা যায়নি। ২–৮০ অক্ষরের একটি বৈধ জায়গার নাম দিন।')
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
      // v8.2: the key lives in the OS keyring and the runtime sidecar reads it into its
      // environment at spawn. Restart the sidecar NOW so the key is live at once —
      // waiting for a manual app restart is how "API key কাজ করছে না" happened.
      try { await invoke('sidecar_restart') } catch { /* the status chip reports it */ }
      setNotice(`${PROVIDERS.find((item) => item.id === provider)?.name} key OS credential store-এ রাখা হয়েছে। রানটাইম রিস্টার্ট হয়েছে — এখন থেকেই AI কাজ করবে।`)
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
      try { await invoke('sidecar_restart') } catch { /* the status chip reports it */ }
      setNotice(`${PROVIDERS.find((item) => item.id === provider)?.name} key OS credential store থেকে সরানো হয়েছে ও রানটাইম রিস্টার্ট হয়েছে।`)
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
          <p>রূপ, গলা, সচেতনতা, এআই ও টুল — সবকিছু এক জায়গায়। Secret কখনো আবার পড়ে দেখানো হয় না।</p>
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

      <div className="settings-tabs" role="tablist" aria-label="সেটিংস বিভাগ">
        {TABS.map((item) => (
          <button key={item.id} type="button" role="tab" aria-selected={tab === item.id}
            className={`settings-tab ${tab === item.id ? 'active' : ''}`} onClick={() => setTab(item.id)}>
            <span aria-hidden>{item.icon}</span>{item.label}
          </button>
        ))}
      </div>

      {savedTick > 0 && tab !== 'persona' && <p className="settings-notice" role="status">সেটিংস সংরক্ষিত ✓</p>}

      <div className="settings-body">
        {tab === 'persona' && <PersonaStudio />}

        {tab === 'general' && (
          <div className="settings-section">
            <div className="settings-section-head">
              <div><span className="settings-kicker">GENERAL · সাধারণ</span><h3>পরিচয় ও আচরণ</h3></div>
            </div>
            <div className="settings-grid2">
              <label className="settings-field"><span>বস-এর নাম</span>
                <input value={settings.bossName} maxLength={40} placeholder="যেমন: হৃদয়"
                  onChange={(e) => update('bossName', e.target.value)} /></label>
              <label className="settings-field"><span>এজেন্টের নাম</span>
                <input value={settings.agentName} maxLength={40} onChange={(e) => update('agentName', e.target.value)} /></label>
              <label className="settings-field"><span>UI ভাষা</span>
                <select value={settings.uiLanguage} onChange={(e) => update('uiLanguage', e.target.value)}>
                  <option>বাংলা</option><option>English</option><option>হিংলিশ</option>
                </select></label>
              <label className="settings-field"><span>WhatsApp নম্বর</span>
                <input value={settings.whatsappNumber} maxLength={30} placeholder="+8801…"
                  onChange={(e) => update('whatsappNumber', e.target.value)} /></label>
            </div>
            <label className="companion-toggle">
              <input type="checkbox" checked={settings.autoStart}
                aria-label="Windows চালু হলে AURA অটো-স্টার্ট"
                onChange={(e) => update('autoStart', e.target.checked)} />
              <span><b>Windows চালু হলে AURA অটো-স্টার্ট</b><small>Startup-এ ব্যাকগ্রাউন্ডে চলবে; মাইক শোনে না যতক্ষণ না তুমি কথা দাও।</small></span>
            </label>

            <div className="settings-section-head sub">
              <div><span className="settings-kicker">LOCAL CONTEXT</span><h3>আবহাওয়ার ডিফল্ট লোকেশন</h3></div>
              <span className="settings-small-status" role="status">{locationLoading ? 'যাচাই হচ্ছে…' : defaultLocation}</span>
            </div>
            <form className="ptt-form" onSubmit={(event) => void saveDefaultLocation(event)}>
              <label className="persona-setting" htmlFor="aura-default-location">শহর / এলাকা</label>
              <input id="aura-default-location" aria-label="ডিফল্ট আবহাওয়ার লোকেশন" value={locationDraft}
                maxLength={80} onChange={(event) => setLocationDraft(event.target.value)}
                placeholder="যেমন: Khulna, Bangladesh" disabled={!inTauri || locationLoading || locationSaving} />
              <p className="persona-description">ডিফল্ট: Khulna, Bangladesh। API থেকে পাওয়া পর্যবেক্ষণের সময় এবং উৎস AURA উত্তরে দেখাবে; সংযোগ ব্যর্থ হলে অনুমান করে আবহাওয়া বলবে না।</p>
              <button className="btn primary" type="submit" disabled={!inTauri || locationLoading || locationSaving || locationDraft.trim().length < 2 || locationDraft.trim().length > 80 || locationDraft.trim() === defaultLocation}>
                {locationSaving ? 'সংরক্ষণ হচ্ছে…' : 'লোকেশন সংরক্ষণ'}
              </button>
            </form>
            {locationNotice && <p className="settings-notice" role="status">{locationNotice}</p>}
            {locationError && <p className="settings-error" role="alert">{locationError}</p>}
          </div>
        )}

        {tab === 'awareness' && (
          <div className="settings-section">
            <div className="settings-section-head">
              <div><span className="settings-kicker">AWARENESS · সচেতনতা</span><h3>প্রোঅ্যাক্টিভ সচেতনতা</h3></div>
              <span className="settings-small-status">সব সুইচ প্রথমে বন্ধ</span>
            </div>
            <p className="settings-section-copy">
              AURA নিজে থেকে কিছু দেখে বা শুনে বলবে — তবে কেবল তুমি চালু করলে। ক্যামেরা বা মাইক
              কখনো ব্যাকগ্রাউন্ডে সাইলেন্টলি রেকর্ড করে না; সব পর্যবেক্ষণের সময় ও ধরন নিচে দেখা যায়।
            </p>
            <div className="settings-grid2">
              <label className="companion-toggle">
                <input type="checkbox" checked={settings.awareness.appWatch}
                  aria-label="খোলা অ্যাপ দেখে সহায়তা অফার"
                  onChange={(e) => update('awareness', { ...settings.awareness, appWatch: e.target.checked })} />
                <span><b>খোলা অ্যাপ দেখে সহায়তা অফার</b><small>যেমন ব্রাউজারে ফর্ম খুললে ফিল-আপ সাজেস্ট করা।</small></span>
              </label>
              <label className="companion-toggle">
                <input type="checkbox" checked={settings.awareness.moodCheck}
                  aria-label="মুড চেক"
                  onChange={(e) => update('awareness', { ...settings.awareness, moodCheck: e.target.checked })} />
                <span><b>মুড চেক</b><small>দিনে কয়েকবার কেমন আছ জিজ্ঞেস করতে পারে।</small></span>
              </label>
              <label className="companion-toggle">
                <input type="checkbox" checked={settings.awareness.selfCall}
                  aria-label="আওয়ারলি সেলফ-কল"
                  onChange={(e) => update('awareness', { ...settings.awareness, selfCall: e.target.checked })} />
                <span><b>আওয়ারলি সেলফ-কল</b><small>ফোন-লিংক সেটআপের পরে সক্রিয়; নইলে অ্যাপে রিমাইন্ডার।</small></span>
              </label>
              <label className="companion-toggle">
                <input type="checkbox" checked={settings.awareness.cameraWatch}
                  aria-label="ক্যামেরা সচেতনতা"
                  onChange={(e) => update('awareness', { ...settings.awareness, cameraWatch: e.target.checked })} />
                <span><b>ক্যামেরা সচেতনতা</b><small>সেটআপ + স্পষ্ট সম্মতি ছাড়া কাজ করে না।</small></span>
              </label>
            </div>
            <label className="settings-field narrow"><span>ক্যামেরা যাচাইয়ের ব্যবধান (মিনিট)</span>
              <input type="number" min={1} max={120} value={settings.awareness.cameraIntervalMin}
                aria-label="ক্যামেরা যাচাইয়ের ব্যবধান (মিনিট)"
                onChange={(e) => update('awareness', { ...settings.awareness, cameraIntervalMin: Number(e.target.value) })} /></label>
          </div>
        )}

        {tab === 'graphics' && (
          <div className="settings-section">
            <div className="settings-section-head">
              <div><span className="settings-kicker">GRAPHICS · গ্রাফিক্স</span><h3>HUD ও অ্যানিমেশন</h3></div>
              <span className="settings-small-status">{settings.graphics.hud.toUpperCase()} · {settings.graphics.fps} FPS</span>
            </div>
            <div className="settings-grid2">
              <label className="settings-field"><span>HUD কোয়ালিটি</span>
                <select value={settings.graphics.hud} aria-label="HUD কোয়ালিটি"
                  onChange={(e) => update('graphics', { ...settings.graphics, hud: e.target.value as AuraSettings['graphics']['hud'] })}>
                  <option value="low">Low — AURA Lite (12 FPS)</option>
                  <option value="medium">Medium (30 FPS)</option>
                  <option value="high">High (60 FPS)</option>
                  <option value="ultra">Ultra (60 FPS+)</option>
                </select></label>
              <label className="settings-field"><span>FPS সীমা</span>
                <input type="number" min={12} max={60} value={settings.graphics.fps} aria-label="FPS সীমা"
                  onChange={(e) => update('graphics', { ...settings.graphics, fps: Number(e.target.value) })} /></label>
            </div>
            <label className="companion-toggle">
              <input type="checkbox" checked={settings.graphics.animations} aria-label="অ্যানিমেশন চালু"
                onChange={(e) => update('graphics', { ...settings.graphics, animations: e.target.checked })} />
              <span><b>অ্যানিমেশন চালু</b><small>বন্ধ করলে কম রিসোর্সে চলবে।</small></span>
            </label>
            <label className="companion-toggle">
              <input type="checkbox" checked={settings.graphics.ambientSound} aria-label="অ্যাম্বিয়েন্ট সাউন্ড"
                onChange={(e) => update('graphics', { ...settings.graphics, ambientSound: e.target.checked })} />
              <span><b>অ্যাম্বিয়েন্ট সাউন্ড</b><small>হালকা পরিবেশ-শব্দ (UI ইফেক্ট)।</small></span>
            </label>
          </div>
        )}

        {tab === 'account' && (
          <div className="settings-section">
            <div className="settings-section-head">
              <div><span className="settings-kicker">ACCOUNT · অ্যাকাউন্ট</span><h3>লাইসেন্স ও পরিচয়</h3></div>
              <span className="settings-small-status">{settings.account.plan || 'AURA Pro'}</span>
            </div>
            <div className="settings-grid2">
              <label className="settings-field"><span>মালিকের নাম</span>
                <input value={settings.account.owner} maxLength={40} placeholder="যেমন: হৃদয় রায়"
                  onChange={(e) => update('account', { ...settings.account, owner: e.target.value })} /></label>
              <label className="settings-field"><span>প্ল্যান</span>
                <input value={settings.account.plan} maxLength={40} readOnly aria-readonly="true" /></label>
              <label className="settings-field"><span>লাইসেন্স কী</span>
                <input type="password" autoComplete="off" value={settings.account.licenseKey} maxLength={40}
                  placeholder="AURA-****-XXXX" aria-label="লাইসেন্স কী"
                  onChange={(e) => update('account', { ...settings.account, licenseKey: e.target.value })} /></label>
              <label className="settings-field"><span>ডিভাইস আইডি</span>
                <input value={settings.account.deviceId} maxLength={40} placeholder="এই পিসির নাম"
                  onChange={(e) => update('account', { ...settings.account, deviceId: e.target.value })} /></label>
            </div>
            <p className="settings-section-copy">লাইসেন্স কী এই ডিভাইসে স্থানীয়ভাবে রাখা হয়; ফর্ম ছেড়ে গেলে আবার দেখানো হয় না।</p>
          </div>
        )}

        {tab === 'voice' && (
          <div className="settings-section">
            <div className="settings-section-head">
              <div><span className="settings-kicker">VOICE & AUDIO · ভয়েস</span><h3>গলা, মাইক ও ওয়েক-ওয়ার্ড</h3></div>
              <span className="settings-small-status">WAKE: {settings.voice.wakeWord}</span>
            </div>
            <div className="settings-grid2">
              <label className="settings-field"><span>মাইক্রোফোন</span>
                <input value={settings.voice.mic} maxLength={60} onChange={(e) => update('voice', { ...settings.voice, mic: e.target.value })} /></label>
              <label className="settings-field"><span>স্পিকার</span>
                <input value={settings.voice.speaker} maxLength={60} onChange={(e) => update('voice', { ...settings.voice, speaker: e.target.value })} /></label>
              <label className="settings-field"><span>Wake word</span>
                <input value={settings.voice.wakeWord} maxLength={30} aria-label="Wake word"
                  onChange={(e) => update('voice', { ...settings.voice, wakeWord: e.target.value })} /></label>
              <label className="settings-field"><span>গেইন (0–10)</span>
                <input type="number" min={0} max={10} step={0.1} value={settings.voice.gain} aria-label="গেইন (0–10)"
                  onChange={(e) => update('voice', { ...settings.voice, gain: Number(e.target.value) })} /></label>
              <label className="settings-field"><span>Echo Guard tail (s)</span>
                <input type="number" min={0} max={5} step={0.1} value={settings.voice.echoGuardTail} aria-label="Echo Guard tail (s)"
                  onChange={(e) => update('voice', { ...settings.voice, echoGuardTail: Number(e.target.value) })} /></label>
              <label className="settings-field"><span>Interrupt sensitivity (ms)</span>
                <input type="number" min={100} max={1500} step={10} value={settings.voice.interruptMs} aria-label="Interrupt sensitivity (ms)"
                  onChange={(e) => update('voice', { ...settings.voice, interruptMs: Number(e.target.value) })} /></label>
            </div>

            <div className="settings-section-head sub">
              <div><span className="settings-kicker">DESKTOP PRESENCE</span><h3>Push-to-talk ও character</h3></div>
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
          </div>
        )}

        {tab === 'ai' && (
          <div className="settings-section">
            <div className="settings-section-head">
              <div><span className="settings-kicker">AI & KEYS · এআই</span><h3>মডেল ও provider</h3></div>
              <span className="settings-small-status">
                {loading ? 'যাচাই হচ্ছে…' : inTauri ? `${Object.values(configured).filter(Boolean).length} / 2 KEYRING` : 'DESKTOP KEYRING ONLY'}
              </span>
            </div>
            <div className="settings-grid2">
              <label className="settings-field"><span>Speech-to-text (STT)</span>
                <select value={settings.ai.stt} aria-label="Speech-to-text (STT)"
                  onChange={(e) => update('ai', { ...settings.ai, stt: e.target.value as AuraSettings['ai']['stt'] })}>
                  <option value="whisper-local">Whisper (লোকাল, বাংলা+ইংরেজি)</option>
                  <option value="gemini-live">Gemini Live</option>
                  <option value="system">সিস্টেম সার্ভিস</option>
                </select></label>
              <label className="settings-field"><span>Whisper মডেল সাইজ</span>
                <select value={settings.ai.whisperModel} aria-label="Whisper মডেল সাইজ"
                  onChange={(e) => update('ai', { ...settings.ai, whisperModel: e.target.value as AuraSettings['ai']['whisperModel'] })}>
                  <option value="tiny">tiny (~75MB)</option>
                  <option value="base">base (~150MB)</option>
                  <option value="small">small (~500MB)</option>
                  <option value="medium">medium (~1.5GB)</option>
                </select></label>
              <label className="settings-field"><span>LLM (পরিকল্পনা)</span>
                <select value={settings.ai.llm} aria-label="LLM (পরিকল্পনা)"
                  onChange={(e) => update('ai', { ...settings.ai, llm: e.target.value as AuraSettings['ai']['llm'] })}>
                  <option value="gemini">Gemini</option>
                  <option value="grok">Grok</option>
                  <option value="ollama-local">Ollama (লোকাল)</option>
                </select></label>
              <label className="settings-field"><span>Text-to-speech (TTS)</span>
                <select value={settings.ai.tts} aria-label="Text-to-speech (TTS)"
                  onChange={(e) => update('ai', { ...settings.ai, tts: e.target.value as AuraSettings['ai']['tts'] })}>
                  <option value="built-in">Built-in offline</option>
                  <option value="gemini">Gemini TTS</option>
                  <option value="elevenlabs">ElevenLabs</option>
                </select></label>
            </div>

            <div className="settings-section-head sub">
              <div><span className="settings-kicker">CONNECTIVITY</span><h3>API keys (OS keyring)</h3></div>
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
          </div>
        )}

        {tab === 'tools' && (
          <div className="settings-section">
            <div className="settings-section-head">
              <div><span className="settings-kicker">TOOLS · টুল</span><h3>কাজের যন্ত্র</h3></div>
            </div>
            <label className="companion-toggle">
              <input type="checkbox" checked={settings.tools.businessMode} aria-label="বিজনেস মোড"
                onChange={(e) => update('tools', { ...settings.tools, businessMode: e.target.checked })} />
              <span><b>বিজনেস মোড</b><small>কল লগ, উদ্দার খাতা ও অর্ডার — বিজনেস কাউন্টার ভিউ চালু থাকবে।</small></span>
            </label>
            <div className="settings-grid2">
              <label className="settings-field"><span>Coding engine</span>
                <input value={settings.tools.codingEngine} maxLength={40} aria-label="Coding engine"
                  onChange={(e) => update('tools', { ...settings.tools, codingEngine: e.target.value })} /></label>
              <label className="settings-field"><span>Screen snap shortcut</span>
                <input value={settings.tools.screenSnapShortcut} maxLength={40} aria-label="Screen snap shortcut"
                  onChange={(e) => update('tools', { ...settings.tools, screenSnapShortcut: e.target.value })} /></label>
            </div>
            <p className="settings-section-copy">
              প্লাগইন, MCP সার্ভার ও ক্রোম ব্রিজের সেটিংস <b>প্লাগইন গ্যারেজ</b> ভিউতে আছে।
              মনে রেখো: <code>run_shell</code> সম্পূর্ণ নিষিদ্ধ — কোনো প্লাগইন বা MCP টুল সেটি পাবে না।
            </p>
          </div>
        )}

        {tab === 'advanced' && (
          <div className="settings-section">
            <div className="settings-section-head">
              <div><span className="settings-kicker">ADVANCED · উন্নত</span><h3>রানটাইম ও মেমোরি</h3></div>
            </div>
            <div className="settings-grid2">
              <label className="settings-field"><span>Memory max context</span>
                <input type="number" min={4} max={100} value={settings.advanced.memoryMaxContext} aria-label="Memory max context"
                  onChange={(e) => update('advanced', { ...settings.advanced, memoryMaxContext: Number(e.target.value) })} /></label>
              <label className="settings-field"><span>Sync ব্যবধান (সেকেন্ড)</span>
                <input type="number" min={5} max={300} value={settings.advanced.syncIntervalSec} aria-label="Sync ব্যবধান (সেকেন্ড)"
                  onChange={(e) => update('advanced', { ...settings.advanced, syncIntervalSec: Number(e.target.value) })} /></label>
              <label className="settings-field"><span>লোকাল সার্ভার পোর্ট</span>
                <input type="number" min={1024} max={65535} value={settings.advanced.serverPort} aria-label="লোকাল সার্ভার পোর্ট"
                  onChange={(e) => update('advanced', { ...settings.advanced, serverPort: Number(e.target.value) })} /></label>
            </div>
            <p className="settings-section-copy">
              সব সেটিংস এই ডিভাইসে (<code>aura.settings.v1</code>) সীমাবদ্ধ আকারে জমা হয় —
              অসীম লম্বা বা অচেনা মান ফেলে দেওয়া হয়।
            </p>
            <button className="btn ghost" type="button" onClick={() => {
              try { localStorage.removeItem('aura.onboarding.v1') } catch { /* ignore */ }
              setNotice('অনবোর্ডিং রিসেট হয়েছে — AURA পরেরবার চালু হলে আবার সেটআপ দেখাবে।')
            }}>অনবোর্ডিং রিসেট করুন</button>
          </div>
        )}
      </div>
    </section>
  )
}
