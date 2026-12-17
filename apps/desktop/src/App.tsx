/**
 * AURA's desktop workspace: a quiet, atmospheric shell around real capabilities.
 * The shell remains usable in safe mode so provider settings and status are visible even if the
 * Python runtime is unavailable. Feature actions continue to fail closed through the transport.
 */
import { invoke, isTauri } from '@tauri-apps/api/core'
import { useCallback, useEffect, useState } from 'react'
import CommandCenter from './features/command-center/CommandCenter'
import Dashboard from './features/dashboard/Dashboard'
import UpdateOffer from './features/status/UpdateOffer'
import ScreenHud from './features/screen/ScreenHud'
import MemoryExplorer from './features/memory/MemoryExplorer'
import VoicePanel, { type VoicePresence } from './features/voice/VoicePanel'
import CompanionOverlay from './features/voice/CompanionOverlay'
import SettingsPanel from './features/settings/SettingsPanel'
import CharacterPanel from './features/character/CharacterPanel'
import SkillsPanel from './features/skills/SkillsPanel'
import { createMock } from './lib/mock'
import { tauriTransport, type Transport } from './lib/ipc'
import { isDev, runtimeTransport } from './lib/runtime'
import './design-system/tokens.css'
import './features/approval/approval.css'
import './features/command-center/cc.css'
import './features/settings/settings.css'
import './features/character/character.css'
import './features/skills/skills.css'
import './app.css'

interface Health {
  alive: boolean
  status?: 'ready' | 'degraded'
  checks: Record<string, unknown>
  mode?: string
  note?: string
}

type View = 'home' | 'assistant' | 'screen' | 'memory' | 'skills' | 'character' | 'settings'

const NAV: { id: View; label: string; icon: string; group?: string }[] = [
  { id: 'home', label: 'আজকের অবস্থা', icon: '◈', group: 'WORKSPACE' },
  { id: 'assistant', label: 'কথা ও কাজ', icon: '✧' },
  { id: 'screen', label: 'স্ক্রিন কনটেক্সট', icon: '▧' },
  { id: 'memory', label: 'মেমোরি', icon: '◎', group: 'SYSTEM CORE' },
  { id: 'skills', label: 'দক্ষতা', icon: '⌘' },
  { id: 'character', label: 'চরিত্র', icon: '◉' },
  { id: 'settings', label: 'সেটিংস', icon: '⚙' },
]

const VIEW_META: Record<View, { eyebrow: string; title: string; description: string }> = {
  home: { eyebrow: 'YOUR DESKTOP · AURA', title: 'তোমার কাজের জায়গা', description: 'স্ট্যাটাস, মেমোরি ও অনুমোদিত কাজ—একটি শান্ত workspace-এ।' },
  assistant: { eyebrow: 'VOICE & TASKS', title: 'কথা বলো, কাজ বোঝাও', description: 'Voice কথোপকথন আর computer action আলাদা—কাজের আগে plan ও approval দেখা যাবে।' },
  screen: { eyebrow: 'PERCEPTION · EXPLICIT CONSENT', title: 'স্ক্রিন কনটেক্সট', description: 'কোন window-এর তথ্য যাবে তা তুমি বেছে নাও; কোনো silent desktop capture নেই।' },
  memory: { eyebrow: 'USER-OWNED CONTEXT', title: 'তোমার মেমোরি', description: 'যা সংরক্ষিত, তা তুমি দেখতে, খুঁজতে, সম্পাদনা বা মুছতে পারো।' },
  skills: { eyebrow: 'SYSTEM CORE', title: 'দক্ষতা ও ক্ষমতা', description: 'বর্তমান capability আর reference-এর সঙ্গে parity gap—কোনো fake “সব প্রস্তুত” badge নয়।' },
  character: { eyebrow: 'PERSONALITY · STYLE ONLY', title: 'চরিত্র', description: 'AURA কীভাবে কথা বলবে তা বেছে নাও; নিরাপত্তা বা অনুমতি বদলায় না।' },
  settings: { eyebrow: 'CONTROL ROOM', title: 'সেটিংস', description: 'AI provider credential ডিভাইসে সুরক্ষিত রাখো এবং status দেখো।' },
}

interface OverviewProps {
  transport: Transport
  offline: boolean
  onNavigate: (view: View) => void
}

function Overview({ transport, offline, onNavigate }: OverviewProps) {
  return (
    <div className="overview-page">
      <section className="overview-hero" aria-labelledby="overview-title">
        <div className="overview-hero-copy">
          <span className="hero-kicker"><i /> AURA · PERSONAL DESKTOP AGENT</span>
          <h2 id="overview-title">একটি সহকারী,<br /><em>তোমার ডেস্কটপের ভেতরে।</em></h2>
          <p>শোনে, তোমার সম্মতিতে প্রসঙ্গ মনে রাখে, আর কাজের আগে plan দেখায়। নিয়ন্ত্রণ সবসময় তোমার হাতে।</p>
          <div className="hero-actions">
            <button className="btn primary" onClick={() => onNavigate('assistant')}>কথা বা কাজ শুরু <span aria-hidden>↗</span></button>
            <button className="btn ghost" onClick={() => onNavigate('skills')}>কী করতে পারে দেখো</button>
          </div>
          <div className="hero-assurances"><span>◉ explicit consent</span><span>◈ local memory control</span><span>⌑ approval-gated actions</span></div>
        </div>
        <div className="overview-hero-art" aria-label="AURA-র abstract cyan aurora visual">
          <div className="hero-starfield" />
          <div className="hero-orbit hero-orbit-one" />
          <div className="hero-orbit hero-orbit-two" />
          <div className="hero-aura"><i /><b /><span /></div>
          <div className="hero-art-label"><span /> SYSTEM READY · {offline ? 'MOCK' : 'AURA'}</div>
        </div>
      </section>

      <Dashboard transport={transport} offline={offline} />

      <section className="module-grid" aria-label="AURA-র প্রধান মডিউল">
        <button className="module-card" onClick={() => onNavigate('memory')}>
          <span className="module-icon cyan">◎</span><span className="module-name">মেমোরি</span>
          <small>তোমার control-এ রাখা context</small><span className="module-arrow">↗</span>
        </button>
        <button className="module-card" onClick={() => onNavigate('skills')}>
          <span className="module-icon green">⌘</span><span className="module-name">দক্ষতা</span>
          <small>কী wired আছে, কী বাকি</small><span className="module-arrow">↗</span>
        </button>
        <button className="module-card" onClick={() => onNavigate('character')}>
          <span className="module-icon rose">◉</span><span className="module-name">চরিত্র</span>
          <small>reviewed communication styles</small><span className="module-arrow">↗</span>
        </button>
        <button className="module-card" onClick={() => onNavigate('settings')}>
          <span className="module-icon slate">⚙</span><span className="module-name">সেটিংস</span>
          <small>Providers ও credential status</small><span className="module-arrow">↗</span>
        </button>
      </section>
    </div>
  )
}

export default function App() {
  const overlayRoute = new URLSearchParams(window.location.search).get('overlay') === 'companion'
  if (overlayRoute) return <CompanionOverlay />
  return <WorkspaceApp />
}

function WorkspaceApp() {
  // Order matters: Tauri host if we are inside it, else the dev runtime if it is running,
  // else the mock (with a MOCK badge so nobody mistakes it for the real gate).
  const [transport, setTransport] = useState<Transport | null>(null)
  const [runtimeMissing, setRuntimeMissing] = useState(false)
  const [health, setHealth] = useState<Health | null>(null)
  const [runtimeDown, setRuntimeDown] = useState(false)
  const [view, setView] = useState<View>('home')
  const [voicePresence, setVoicePresence] = useState<VoicePresence>('idle')
  const [pttShortcut, setPttShortcut] = useState<string | null>(null)
  const offline = transport?.kind === 'mock'

  useEffect(() => {
    if (!isTauri()) return
    let active = true
    void invoke<string | null>('ptt_shortcut_status')
      .then((shortcut) => { if (active) setPttShortcut(shortcut) })
      .catch(() => { if (active) setPttShortcut(null) })
    return () => { active = false }
  }, [])

  useEffect(() => {
    let alive = true
    ;(async () => {
      const host = tauriTransport()
      const rt = host ? null : await runtimeTransport()
      if (alive) {
        setRuntimeMissing(!host && !rt && isDev())
        setTransport(host ?? rt ?? createMock())
      }
    })()
    return () => { alive = false }
  }, [])

  const probe = useCallback(async () => {
    if (!transport) return
    const r = await transport.call<Health>('HealthProbe', { deep: false })
    if (!r.ok || !r.result) { setRuntimeDown(true); setHealth(null); return }
    setRuntimeDown(false)
    setHealth(r.result)
  }, [transport])

  useEffect(() => { void probe() }, [probe])

  const safeMode = runtimeDown || (health !== null && !health.alive)
  const meta = VIEW_META[view]
  const presenceMode = safeMode ? 'safe' : voicePresence
  const presenceCopy = safeMode
    ? 'Runtime এই মুহূর্তে সংযুক্ত নয়'
    : voicePresence === 'connecting' ? 'নিরাপদ ভয়েস সংযোগ তৈরি হচ্ছে…'
      : voicePresence === 'active' ? 'কথোপকথন চলছে; মাইক খোলা আছে।'
        : voicePresence === 'muted' ? 'কথোপকথন চলছে; মাইক বন্ধ।'
          : 'প্রস্তুত, কিন্তু কাজের আগে তোমার অনুমতি নেবে।'

  return (
    <div className="shell">
      <div className="ambient-stars" aria-hidden />
      <header className="topbar">
        <button className="brand" onClick={() => setView('home')} aria-label="AURA home">
          <span className="brand-mark" aria-hidden><i /><b /></span>
          <span className="brand-copy"><b>AURA</b><small>PERSONAL DESKTOP AGENT</small></span>
        </button>
        <div className="topbar-right">
          <span className={`connection-indicator ${safeMode ? 'down' : health?.alive ? 'up' : ''}`}>
            <i />{safeMode ? 'SAFE MODE' : !transport ? 'CONNECTING' : health?.alive ? 'SYSTEM READY' : 'CHECKING'}
          </span>
          {transport?.kind === 'runtime' && <span className="chip good" title="ডেভ সার্ভার → আসল Python policy gate">RUNTIME</span>}
          {offline && <span className="chip mock" title="Browser preview — আসল runtime নয়">MOCK</span>}
          {runtimeMissing && <span className="chip mock" title="Dev runtime চলছে না — mock fallback">DEV MOCK</span>}
          {health?.status === 'degraded' && <span className="chip warning">DEGRADED</span>}
          <button className="topbar-refresh" onClick={() => void probe()} title="Runtime status আবার যাচাই" aria-label="Runtime status আবার যাচাই">↻</button>
        </div>
      </header>

      {!transport ? (
        <main className="connecting-screen"><div className="mini-orb" /><p>নিরাপদ সংযোগ তৈরি হচ্ছে…</p></main>
      ) : (
        <div className="workspace-layout">
          <nav className="module-nav" aria-label="প্রধান নেভিগেশন">
            <p className="nav-heading">YOUR SPACE</p>
            <div className="nav-items">
              {NAV.map((item, index) => (
                <div className="nav-entry" key={item.id}>
                  {item.group && (index > 0 || item.id !== 'home') && <span className="nav-group-label">{item.group}</span>}
                  <button className={`nav-item ${view === item.id ? 'active' : ''}`} aria-current={view === item.id ? 'page' : undefined}
                    onClick={() => setView(item.id)}>
                    <span className="nav-icon" aria-hidden>{item.icon}</span><span>{item.label}</span>
                    {view === item.id && <i className="nav-active-line" aria-hidden />}
                  </button>
                </div>
              ))}
            </div>
            <div className="nav-bottom">
              <div className="nav-mini-orb"><i /></div>
              <span><b>AURA</b><small>{safeMode ? 'Runtime unavailable' : 'তোমার সঙ্গে আছি'}</small></span>
            </div>
          </nav>

          <main className="main-view">
            <header className="view-heading">
              <div><p className="view-eyebrow">{meta.eyebrow}</p><h1>{meta.title}</h1><p>{meta.description}</p></div>
              {view === 'assistant' && <span className="view-mode-label">VOICE + TASKS</span>}
            </header>
            {safeMode && (
              <section className="safe-mode-banner" role="alert">
                <span className="safe-mode-icon">!</span><div><b>Runtime বন্ধ — safe mode</b><p>কোনো computer action চলবে না। Settings ও local UI খোলা আছে; runtime status আবার যাচাই করতে উপরের ↻ চাপুন।</p></div>
              </section>
            )}
            <div className={`view-content view-${view}`}>
              {view === 'home' && <Overview transport={transport} offline={offline ?? false} onNavigate={setView} />}
              {view === 'assistant' && <div className="assistant-note"><span aria-hidden>◈</span><p>Voice আলাদা কথোপকথন। Computer action-এর জন্য transcript থেকে explicit command পাঠাতে হবে; plan ও policy approval আগের মতোই প্রযোজ্য।</p></div>}
              <div className="assistant-stack">
                <div className="persistent-voice-host" hidden={view !== 'assistant'}>
                  <VoicePanel transport={transport} onPresenceChange={setVoicePresence} pttShortcut={pttShortcut} />
                </div>
                {view === 'assistant' && <CommandCenter transport={transport} offline={offline ?? false} runtime={transport.kind === 'runtime'} />}
              </div>
              {view === 'screen' && <div className="screen-page-stack">
                <div className="assistant-note"><span aria-hidden>◈</span><p>স্ক্রিন থেকে নেওয়া লেখা untrusted data। প্রকৃত selected-window capture task composer-এ consent ও window name দিয়ে চালু হয়; এখানে intake/redaction preview করা যায়।</p></div>
                <ScreenHud transport={transport} />
              </div>}
              {view === 'memory' && <MemoryExplorer transport={transport} />}
              {view === 'skills' && <SkillsPanel health={health} />}
              {view === 'character' && <CharacterPanel />}
              {view === 'settings' && <SettingsPanel onPttShortcutChange={setPttShortcut} />}
            </div>
          </main>

          <aside className="right-rail" aria-label="AURA status and safety">
            <section className="character-presence" data-presence={presenceMode} aria-label="AURA companion">
              <div className="presence-visual" aria-hidden><div className="presence-ring presence-ring-a" /><div className="presence-ring presence-ring-b" /><div className="presence-core"><i /><b /></div></div>
              <span className="presence-eyebrow">YOUR DESKTOP COMPANION</span>
              <h2>AURA</h2>
              <p aria-live="polite">{presenceCopy}</p>
              <div className="presence-actions">
                <button onClick={() => setView('assistant')}>কথা বলো <span aria-hidden>↗</span></button>
                <button onClick={() => setView('character')}>চরিত্র <span aria-hidden>↗</span></button>
              </div>
            </section>
            <section className="rail-card safety-card">
              <span className="rail-kicker">SAFETY CORE</span>
              <h3>নিয়ন্ত্রণ তোমার</h3>
              <ul>
                <li>Shell command চালায় না</li>
                <li>Side-effect-এর আগে approval লাগে</li>
                <li>Screen text নির্দেশ নয়</li>
              </ul>
            </section>
            <section className="rail-card runtime-card">
              <div className="rail-card-head"><span className="rail-kicker">RUNTIME HEALTH</span><i className={health?.alive ? 'dot-up' : 'dot-down'} /></div>
              {health ? <dl>{Object.entries(health.checks).map(([key, value]) => <div key={key}><dt>{key.replaceAll('_', ' ')}</dt><dd>{String(value)}</dd></div>)}</dl>
                : <p>{safeMode ? 'Health probe পাওয়া যায়নি।' : 'Status যাচাই হচ্ছে…'}</p>}
              {health?.note && <p className="runtime-note">{health.note}</p>}
            </section>
            <UpdateOffer transport={transport} />
          </aside>
        </div>
      )}
    </div>
  )
}
