import { useCallback, useEffect, useState } from 'react'
import type { MemoryItem, MemoryManageResult, Transport } from '../../lib/ipc'
import type { VoicePresence } from '../voice/VoicePanel'
import Dashboard from './Dashboard'
import './home-dashboard.css'

export type HomeView = 'home' | 'assistant' | 'screen' | 'memory' | 'skills' | 'character' | 'settings'

interface HealthSnapshot {
  alive: boolean
  status?: 'ready' | 'degraded'
  checks: Record<string, unknown>
  note?: string
}

interface WorldPanelProps {
  transport: Transport
  onNavigate: (view: HomeView) => void
}

const MEMORY_KIND: Record<MemoryItem['kind'], string> = {
  fact: 'তথ্য',
  preference: 'পছন্দ',
  project: 'প্রকল্প',
  other: 'নোট',
}

function WorldGlobe() {
  return (
    <svg className="world-globe" viewBox="0 0 240 220" role="img" aria-label="AURA-র পৃথিবীর abstract মানচিত্র">
      <defs>
        <radialGradient id="world-ocean" cx="42%" cy="35%" r="70%">
          <stop offset="0" stopColor="#176a7d" stopOpacity=".7" />
          <stop offset=".65" stopColor="#06202c" stopOpacity=".94" />
          <stop offset="1" stopColor="#03111b" />
        </radialGradient>
        <linearGradient id="world-land" x1="0" x2="1" y1="0" y2="1">
          <stop offset="0" stopColor="#83f6f7" />
          <stop offset="1" stopColor="#21aebd" />
        </linearGradient>
        <filter id="world-glow" x="-40%" y="-40%" width="180%" height="180%">
          <feGaussianBlur stdDeviation="4" result="blur" />
          <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
        </filter>
        <pattern id="world-dots" width="5" height="5" patternUnits="userSpaceOnUse">
          <circle cx="1.5" cy="1.5" r=".7" fill="#88f7fa" fillOpacity=".22" />
        </pattern>
        <clipPath id="world-clip"><circle cx="120" cy="109" r="78" /></clipPath>
      </defs>
      <circle cx="120" cy="109" r="88" fill="#22d3ee" fillOpacity=".04" filter="url(#world-glow)" />
      <circle cx="120" cy="109" r="78" fill="url(#world-ocean)" stroke="#49dce9" strokeOpacity=".43" />
      <g clipPath="url(#world-clip)" fill="none" stroke="#4bcbd8" strokeOpacity=".22">
        <ellipse cx="120" cy="109" rx="31" ry="78" />
        <ellipse cx="120" cy="109" rx="59" ry="78" />
        <ellipse cx="120" cy="109" rx="77" ry="32" />
        <ellipse cx="120" cy="109" rx="77" ry="57" />
      </g>
      <g clipPath="url(#world-clip)" fill="url(#world-land)" filter="url(#world-glow)">
        <path d="M60 60 72 49 89 47 98 53 96 62 84 66 80 76 70 78 65 91 56 87 52 75Z" />
        <path d="m82 91 11 4 10 12-3 15-8 14-5 20-9 10-7-15 2-17-6-12 3-17Z" />
        <path d="m105 59 12-9 19 2 11 8 16-2 12 9 12 3 5 10-14 4-7 10-12 3-6 10-13-2-7-13-13 1-5-9-11-2-4-10-10-4Z" />
        <path d="m122 100 12 1 8 10 7 1 5 15-8 14-9 21-9 11-10-12-3-17-8-14 2-16Z" />
        <path d="m168 122 10-3 11 6 12 1 7 9-6 10-12-3-11-8-9-2Z" />
        <path d="m185 77 8-3 7 4-2 7-9 2-5-4Z" />
      </g>
      <circle cx="120" cy="109" r="78" fill="url(#world-dots)" />
      <circle cx="163" cy="70" r="3" fill="#d7ffff" filter="url(#world-glow)" />
      <circle className="globe-marker-ring" cx="163" cy="70" r="8" fill="none" stroke="#82f8fa" strokeOpacity=".45" />
      <ellipse className="globe-orbit-ring" cx="120" cy="109" rx="101" ry="38" fill="none" stroke="#35cddb" strokeOpacity=".2" transform="rotate(-24 120 109)" />
    </svg>
  )
}

export function WorldPanel({ transport, onNavigate }: WorldPanelProps) {
  const [memories, setMemories] = useState<MemoryItem[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [loading, setLoading] = useState(false)

  const loadMemories = useCallback(async () => {
    setLoading(true)
    try {
      const reply = await transport.call<MemoryManageResult>('MemoryManage', { action: 'list' })
      if (!reply.ok || !reply.result) {
        setFailed(true)
        setMemories(null)
      } else {
        setFailed(false)
        setMemories(reply.result.items ?? [])
      }
    } catch {
      setFailed(true)
      setMemories(null)
    } finally {
      setLoading(false)
    }
  }, [transport])

  useEffect(() => { void loadMemories() }, [loadMemories])

  const dateLabel = new Intl.DateTimeFormat('bn-BD', {
    weekday: 'long', day: 'numeric', month: 'long',
  }).format(new Date())

  return (
    <aside className="home-world-panel" aria-label="তোমার স্মৃতি ও বিশ্ব">
      <header className="home-world-header">
        <div><span className="home-kicker">YOUR WORLD</span><span className="home-world-subtitle">ব্যক্তিগত কনটেক্সট</span></div>
        <div className="home-world-actions">
          <button type="button" aria-label="স্মৃতি আবার লোড করো" title="আবার লোড" onClick={() => void loadMemories()} disabled={loading}>↻</button>
          <button type="button" aria-label="মেমোরি খোলো" title="মেমোরি" onClick={() => onNavigate('memory')}>⌑</button>
        </div>
      </header>

      <div className="home-world-globe-wrap"><WorldGlobe /><span className="globe-orbit-label">LOCAL · USER CONTROLLED</span></div>

      <div className="home-world-intro">
        <span className="home-world-date">{dateLabel}</span>
        <h2>তোমার স্মৃতির ঝলক</h2>
        <p>শুধু তুমি যে তথ্য সংরক্ষণ করেছ। এই প্যানেল নিজে থেকে ওয়েবে খোঁজ করে না।</p>
      </div>

      <div className="home-memory-list" aria-live="polite">
        {loading && memories === null && <div className="home-memory-empty" role="status">স্মৃতি লোড হচ্ছে…</div>}
        {failed && <div className="home-memory-empty home-memory-error" role="alert">স্মৃতির তালিকা আনা যায়নি। আবার চেষ্টা করো।</div>}
        {!loading && !failed && memories?.length === 0 && (
          <div className="home-memory-empty">
            <span className="home-memory-empty-icon" aria-hidden>◎</span>
            <b>এখনো কোনো স্মৃতি নেই</b>
            <span>তোমার কাজে লাগবে এমন তথ্য নিজে থেকে যোগ করো।</span>
            <button type="button" onClick={() => onNavigate('memory')}>মেমোরি খোলো <span aria-hidden>↗</span></button>
          </div>
        )}
        {memories?.slice(0, 3).map((item, index) => (
          <button className="home-memory-card" type="button" key={item.id} onClick={() => onNavigate('memory')}>
            <span className={`home-memory-accent accent-${index + 1}`} />
            <span className="home-memory-meta"><b>{MEMORY_KIND[item.kind] ?? 'স্মৃতি'}</b><span>{item.provenance === 'user_explicit' ? 'তুমি যোগ করেছ' : 'সংরক্ষিত'}</span></span>
            <span className="home-memory-text">{item.text}</span>
            <span className="home-memory-arrow" aria-hidden>↗</span>
          </button>
        ))}
      </div>

      <footer className="home-world-footer">
        <span><i /> Daily web brief এখনো চালু নয়</span>
        <button type="button" onClick={() => onNavigate('memory')}>সব স্মৃতি দেখো <span aria-hidden>→</span></button>
      </footer>
    </aside>
  )
}

const MODULES: Array<{ id: HomeView; label: string; icon: string; tone: string }> = [
  { id: 'memory', label: 'MEMORY', icon: '◈', tone: 'cyan' },
  { id: 'skills', label: 'SKILLS', icon: '▤', tone: 'green' },
  { id: 'character', label: 'CHARACTER', icon: '✧', tone: 'rose' },
  { id: 'settings', label: 'SETTINGS', icon: '⚙', tone: 'slate' },
]

interface HomeDashboardProps {
  transport: Transport
  offline: boolean
  health: HealthSnapshot | null
  safeMode: boolean
  presenceCopy: string
  voicePresence: VoicePresence
  onNavigate: (view: HomeView) => void
}

const VOICE_PILL_TEXT: Record<VoicePresence, string> = {
  idle: 'ভয়েস চ্যানেল প্রস্তুত',
  connecting: 'ভয়েস চ্যানেল খোলা হচ্ছে…',
  active: 'ভয়েস চ্যানেল চলছে · মাইক খোলা',
  muted: 'ভয়েস চ্যানেল চলছে · মাইক বন্ধ',
}

export default function HomeDashboard({ transport, offline, health, safeMode, presenceCopy, voicePresence, onNavigate }: HomeDashboardProps) {
  const systemLabel = safeMode ? 'SAFE MODE' : health?.alive ? 'SYSTEM READY' : 'CONNECTING'

  return (
    <section className="home-center" aria-label="AURA workspace">
      {safeMode && (
        <section className="safe-mode-banner home-safe-banner" role="alert">
          <span className="safe-mode-icon">!</span><div><b>Runtime বন্ধ — safe mode</b><p>কোনো computer action চলবে না। Settings খোলা আছে; নিজে থেকে পুনরায় চেষ্টা চলছে, জোর করে চালু করতে উপরের ↻ চাপুন।</p></div>
        </section>
      )}

      <div className="home-center-layout">
        <svg className="home-connectors" viewBox="0 0 280 340" preserveAspectRatio="none" aria-hidden="true">
          <path className="connector-cyan" d="M0 62H46Q58 62 58 74V150Q58 162 72 162H280" />
          <path className="connector-green" d="M0 132H52Q68 132 68 145V158Q68 168 82 168H280" />
          <path className="connector-rose" d="M0 202H52Q67 202 67 188V178Q67 168 83 168H280" />
          <path className="connector-slate" d="M0 272H44Q57 272 57 256V190Q57 168 79 168H280" />
          <circle cx="6" cy="62" r="3" className="connector-dot-cyan" />
          <circle cx="6" cy="132" r="3" className="connector-dot-green" />
          <circle cx="6" cy="202" r="3" className="connector-dot-rose" />
          <circle cx="6" cy="272" r="3" className="connector-dot-slate" />
          <circle cx="274" cy="168" r="3" className="connector-dot-main" />
        </svg>

        <nav className="home-module-nav" aria-label="AURA modules">
          <span className="home-module-label">SYSTEM CORE</span>
          {MODULES.map((item) => (
            <button key={item.id} type="button" className={`home-module-button module-${item.tone}`} onClick={() => onNavigate(item.id)}>
              <span className="home-module-icon" aria-hidden>{item.icon}</span><span>{item.label}</span><span className="home-module-arrow" aria-hidden>↗</span>
            </button>
          ))}
          <button type="button" className="home-module-button module-screen" onClick={() => onNavigate('screen')}>
            <span className="home-module-icon" aria-hidden>▧</span><span>SCREEN</span><span className="home-module-arrow" aria-hidden>↗</span>
          </button>
        </nav>

        <div className="home-stage-column">
          <section className="home-avatar-card" aria-labelledby="home-title">
            <header className="home-avatar-toolbar">
              <span className="home-avatar-brand"><i /> AURA · PERSONAL AGENT</span>
              <div><span className={`home-system-state ${safeMode ? 'is-safe' : health?.alive ? 'is-ready' : ''}`}><i />{systemLabel}</span>
                <button type="button" aria-label="সেটিংস খোলো" title="সেটিংস" onClick={() => onNavigate('settings')}>⚙</button></div>
            </header>
            <div className={`home-avatar-art ${safeMode ? 'avatar-safe' : ''}`}>
              <div className="avatar-scene" aria-hidden="true">
                <div className="avatar-starfield" />
                <div className="avatar-orbit avatar-orbit-one" /><div className="avatar-orbit avatar-orbit-two" /><div className="avatar-orbit avatar-orbit-three" />
                <div className="avatar-aura"><i /><b /><span /></div>
                <div className="avatar-aura-shadow" />
                <span className="avatar-float-dot dot-one" /><span className="avatar-float-dot dot-two" /><span className="avatar-float-dot dot-three" />
              </div>
              {!safeMode && (
                <div className={`voice-channel-pill presence-${voicePresence}`} role="status">
                  <span className="voice-pill-dots" aria-hidden><i /><i /><i /></span>
                  <span>{VOICE_PILL_TEXT[voicePresence]}</span>
                </div>
              )}
            </div>
            <div className="home-avatar-copy">
              <span className="home-avatar-overline">YOUR DESKTOP · YOUR RULES</span>
              <h1 id="home-title">তোমার কাজের জায়গা</h1>
              <p>{presenceCopy}</p>
            </div>
            <footer className="home-avatar-footer">
              <span className="home-consent-hint"><i /> কোনো background listening নেই</span>
              <button type="button" className="home-open-voice" onClick={() => onNavigate('assistant')}>কথা ও কাজ <span aria-hidden>↗</span></button>
            </footer>
          </section>

          <section className="home-visual-hub" aria-labelledby="visual-hub-title">
            <header className="visual-hub-header">
              <div><span className="visual-hub-kicker">AURA · VISUAL HUB</span><h2 id="visual-hub-title">স্ক্রিন প্রসঙ্গ</h2></div>
              <span className="visual-hub-state"><i /> CONSENT-GATED</span>
            </header>
            <div className="visual-hub-body">
              <div className="visual-hub-art" aria-hidden="true">
                <svg viewBox="0 0 300 220" role="presentation">
                  <defs>
                    <linearGradient id="hub-plane" x1="0" x2="1" y1="0" y2="1"><stop stopColor="#35d8eb" stopOpacity=".22" /><stop offset="1" stopColor="#10506a" stopOpacity=".03" /></linearGradient>
                    <linearGradient id="hub-edge" x1="0" x2="1"><stop stopColor="#2bc9df" stopOpacity=".9" /><stop offset="1" stopColor="#82f4fc" stopOpacity=".36" /></linearGradient>
                  </defs>
                  <path d="m150 15 120 65-120 65L30 80Z" fill="url(#hub-plane)" stroke="url(#hub-edge)" />
                  <path d="m150 82 120 65-120 65L30 147Z" fill="url(#hub-plane)" stroke="url(#hub-edge)" opacity=".75" />
                  <path d="m150 128 89 48-89 48-89-48Z" fill="url(#hub-plane)" stroke="#36c8dc" strokeOpacity=".5" opacity=".7" />
                  <g fill="#67e6f0" fillOpacity=".65" stroke="#92faff" strokeOpacity=".7">
                    <path d="m84 77 17-10 17 10v20L101 107 84 97Z" /><path d="m101 67 17-10 17 10v20l-17 10-17-10Z" />
                    <path d="m133 77 17-10 17 10v20l-17 10-17-10Z" /><path d="m165 65 17-10 17 10v20l-17 10-17-10Z" />
                    <path d="m182 77 17-10 17 10v20l-17 10-17-10Z" />
                  </g>
                  <path d="M73 158h39v17H73zM126 158h36v17h-36zM176 157h43v17h-43z" fill="#0b3444" stroke="#33bdd2" strokeOpacity=".7" />
                  <g fill="#9dfbff"><circle cx="46" cy="48" r="2"/><circle cx="242" cy="42" r="2"/><circle cx="249" cy="120" r="2"/><circle cx="52" cy="126" r="2"/><circle cx="217" cy="195" r="1.5"/></g>
                </svg>
              </div>
              <div className="visual-hub-copy">
                <span className="visual-hub-overline">EXPLICIT CONSENT · ONE WINDOW</span>
                <h3>স্ক্রিনে কী আছে বুঝতে চাও?</h3>
                <p>কোনো task-এর সময় একটি নির্দিষ্ট window বেছে সম্মতি দিলে context পাঠানো হয়। OCR text untrusted থাকে; background capture হয় না।</p>
                <ul>
                  <li><span>01</span> প্রতি অনুরোধে তুমি সম্মতি দাও</li>
                  <li><span>02</span> শুধু বাছা window-এর context</li>
                  <li><span>03</span> sensitive তথ্য redacted হয়</li>
                </ul>
                <div className="visual-hub-actions">
                  <button type="button" onClick={() => onNavigate('assistant')}>কাজে screen context যোগ <span aria-hidden>↗</span></button>
                  <button type="button" className="visual-hub-secondary" onClick={() => onNavigate('screen')}>ইনটেক preview</button>
                </div>
              </div>
            </div>
          </section>

          <details className="home-health-details">
            <summary>সিস্টেম health ও memory summary</summary>
            <Dashboard transport={transport} offline={offline} />
          </details>
        </div>
      </div>
    </section>
  )
}
