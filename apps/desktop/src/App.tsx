/**
 * AURA's desktop workspace: a quiet, atmospheric shell around real capabilities.
 * The shell remains usable in safe mode so provider settings and status are visible even if the
 * Python runtime is unavailable. Feature actions continue to fail closed through the transport.
 */
import { invoke, isTauri } from '@tauri-apps/api/core'
import { useCallback, useEffect, useState } from 'react'
import CommandCenter from './features/command-center/CommandCenter'
import HomeDashboard, { WorldPanel, type HomeView } from './features/dashboard/HomeDashboard'
import { HomeChat, HomeNotes } from './features/dashboard/HomeChat'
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
import { applyTheme, initialTheme, storeTheme, toggleTheme, type Theme } from './lib/theme'
import './design-system/tokens.css'
import './features/approval/approval.css'
import './features/command-center/cc.css'
import './features/settings/settings.css'
import './features/character/character.css'
import './features/skills/skills.css'
import './app.css'
import './design-system/light.css'

interface Health {
  alive: boolean
  status?: 'ready' | 'degraded'
  checks: Record<string, unknown>
  mode?: string
  note?: string
}

const NAV: { id: HomeView; label: string; icon: string; group?: string }[] = [
  { id: 'home', label: 'আজকের অবস্থা', icon: '◈', group: 'WORKSPACE' },
  { id: 'assistant', label: 'কথা ও কাজ', icon: '✧' },
  { id: 'screen', label: 'স্ক্রিন কনটেক্সট', icon: '▧' },
  { id: 'memory', label: 'মেমোরি', icon: '◎', group: 'SYSTEM CORE' },
  { id: 'skills', label: 'দক্ষতা', icon: '⌘' },
  { id: 'character', label: 'চরিত্র', icon: '◉' },
  { id: 'settings', label: 'সেটিংস', icon: '⚙' },
]

const VIEW_META: Record<HomeView, { eyebrow: string; title: string; description: string }> = {
  home: { eyebrow: 'YOUR DESKTOP · AURA', title: 'তোমার কাজের জায়গা', description: 'স্ট্যাটাস, মেমোরি ও অনুমোদিত কাজ—একটি শান্ত workspace-এ।' },
  assistant: { eyebrow: 'VOICE & TASKS', title: 'কথা বলো, কাজ বোঝাও', description: 'Voice কথোপকথন আর computer action আলাদা—কাজের আগে plan ও approval দেখা যাবে।' },
  screen: { eyebrow: 'PERCEPTION · EXPLICIT CONSENT', title: 'স্ক্রিন কনটেক্সট', description: 'কোন window-এর তথ্য যাবে তা তুমি বেছে নাও; কোনো silent desktop capture নেই।' },
  memory: { eyebrow: 'USER-OWNED CONTEXT', title: 'তোমার মেমোরি', description: 'যা সংরক্ষিত, তা তুমি দেখতে, খুঁজতে, সম্পাদনা বা মুছতে পারো।' },
  skills: { eyebrow: 'SYSTEM CORE', title: 'দক্ষতা ও ক্ষমতা', description: 'বর্তমান capability আর reference-এর সঙ্গে parity gap—কোনো fake “সব প্রস্তুত” badge নয়।' },
  character: { eyebrow: 'PERSONALITY · STYLE ONLY', title: 'চরিত্র', description: 'AURA কীভাবে কথা বলবে তা বেছে নাও; নিরাপত্তা বা অনুমতি বদলায় না।' },
  settings: { eyebrow: 'CONTROL ROOM', title: 'সেটিংস', description: 'AI provider credential ডিভাইসে সুরক্ষিত রাখো এবং status দেখো।' },
}

export default function App() {
  const overlayRoute = new URLSearchParams(window.location.search).get('overlay') === 'companion'
  if (overlayRoute) return <CompanionOverlay />
  return <WorkspaceApp />
}

function WorkspaceApp() {
  // Prefer the native host, then the local development runtime, then the explicitly-labelled mock.
  const [transport, setTransport] = useState<Transport | null>(null)
  const [runtimeMissing, setRuntimeMissing] = useState(false)
  const [health, setHealth] = useState<Health | null>(null)
  const [runtimeDown, setRuntimeDown] = useState(false)
  const [view, setView] = useState<HomeView>('home')
  const [voicePresence, setVoicePresence] = useState<VoicePresence>('idle')
  const [pttShortcut, setPttShortcut] = useState<string | null>(null)
  // Right rail: the chat box is the default; live voice is one click away, notes is a tab.
  const [railTab, setRailTab] = useState<'voice' | 'notes'>('voice')
  const [voiceOpen, setVoiceOpen] = useState(false)
  const [theme, setTheme] = useState<Theme>(() => initialTheme())
  const offline = transport?.kind === 'mock'

  useEffect(() => {
    applyTheme(theme)
  }, [theme])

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

  // v7.3 self-heal: while the runtime is down, keep re-probing on a gentle loop — a frozen
  // runtime can take minutes (antivirus scan of the sidecar, slow disk) and the user should
  // not have to babysit the ↻ button for it to come back.
  useEffect(() => {
    if (!runtimeDown) return
    const timer = window.setInterval(() => { void probe() }, 8000)
    return () => window.clearInterval(timer)
  }, [runtimeDown, probe])

  const refresh = useCallback(async () => {
    if (isTauri()) {
      try { await invoke('sidecar_restart') } catch { /* the probe below reports the truth */ }
    }
    await probe()
  }, [probe])

  const safeMode = runtimeDown || (health !== null && !health.alive)
  const meta = VIEW_META[view]
  const presenceMode = safeMode ? 'safe' : voicePresence
  const presenceCopy = safeMode
    ? 'Runtime এই মুহূর্তে সংযুক্ত নয়'
    : voicePresence === 'connecting' ? 'নিরাপদ ভয়েস সংযোগ তৈরি হচ্ছে…'
      : voicePresence === 'active' ? 'কথোপকথন চলছে; মাইক খোলা আছে।'
        : voicePresence === 'muted' ? 'কথোপকথন চলছে; মাইক বন্ধ।'
          : 'প্রস্তুত, কিন্তু কাজের আগে তোমার অনুমতি নেবে।'
  const voiceRail = view === 'home' || view === 'assistant'

  return (
    <div className="shell">
      <div className="ambient-stars" aria-hidden />
      <header className="topbar">
        <button className="brand" onClick={() => setView('home')} aria-label="AURA home">
          <span className="brand-mark" aria-hidden><i /><b /></span>
          <span className="brand-copy"><b>AURA</b><small>PERSONAL DESKTOP AGENT</small></span>
        </button>
        <nav className="topbar-nav" aria-label="দ্রুত নেভিগেশন">
          <button type="button" onClick={() => setView('memory')} aria-current={view === 'memory' ? 'page' : undefined}>MEMORY</button>
          <button type="button" onClick={() => setView('skills')} aria-current={view === 'skills' ? 'page' : undefined}>SKILLS</button>
          <button type="button" onClick={() => setView('settings')} aria-current={view === 'settings' ? 'page' : undefined}>SETTINGS</button>
        </nav>
        <div className="topbar-right">
          <span className="manual-context-pill" title="AURA ব্যাকগ্রাউন্ডে স্ক্রিন বা মাইক পর্যবেক্ষণ করে না"><i />MANUAL CONTEXT</span>
          <span className={`connection-indicator ${safeMode ? 'down' : health?.alive ? 'up' : ''}`}>
            <i />{safeMode ? 'SAFE MODE' : !transport ? 'CONNECTING' : health?.alive ? 'SYSTEM READY' : 'CHECKING'}
          </span>
          {transport?.kind === 'runtime' && <span className="chip good" title="ডেভ সার্ভার → আসল Python policy gate">RUNTIME</span>}
          {offline && <span className="chip mock" title="Browser preview — আসল runtime নয়">MOCK</span>}
          {runtimeMissing && <span className="chip mock" title="Dev runtime চলছে না — mock fallback">DEV MOCK</span>}
          {health?.status === 'degraded' && <span className="chip warning">DEGRADED</span>}
          <button
            className="topbar-theme"
            type="button"
            title="থিম বদলাও"
            aria-label={theme === 'dark' ? 'লাইট থিম চালুকরো' : 'ডার্ক থিম চালুকরো'}
            onClick={() => {
              const next = toggleTheme(theme)
              storeTheme(next)
              setTheme(next)
            }}
          >
            {theme === 'dark' ? '☀' : '☾'}
          </button>
          <button className="topbar-refresh" onClick={() => void refresh()} title="রানটাইম পুনরায় চালু করে যাচাই" aria-label="Runtime status আবার যাচাই">↻</button>
        </div>
      </header>

      {!transport ? (
        <main className="connecting-screen"><div className="mini-orb" /><p>নিরাপদ সংযোগ তৈরি হচ্ছে…</p></main>
      ) : (
        <div className={`workspace-layout ${view === 'home' ? 'workspace-home' : ''} ${view === 'assistant' ? 'workspace-voice' : ''}`}>
          {view === 'home' ? (
            <WorldPanel transport={transport} onNavigate={setView} />
          ) : (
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
          )}

          <main className={`main-view ${view === 'home' ? 'home-main' : ''}`}>
            {view === 'home' ? (
              <HomeDashboard
                transport={transport}
                offline={offline ?? false}
                health={health}
                safeMode={safeMode}
                presenceCopy={presenceCopy}
                voicePresence={voicePresence}
                onNavigate={setView}
              />
            ) : (
              <>
                <header className="view-heading">
                  <div><p className="view-eyebrow">{meta.eyebrow}</p><h1>{meta.title}</h1><p>{meta.description}</p></div>
                  {view === 'assistant' && <span className="view-mode-label">VOICE + TASKS</span>}
                </header>
                {safeMode && (
                  <section className="safe-mode-banner" role="alert">
                    <span className="safe-mode-icon">!</span><div><b>Runtime বন্ধ — safe mode</b><p>কোনো computer action চলবে না। Settings ও local UI খোলা আছে। নিজে থেকে পুনরায় চেষ্টা চলছে; জোর করে এখনই চালু করতে উপরের ↻ চাপুন।</p></div>
                  </section>
                )}
                <div className={`view-content view-${view}`}>
                  {view === 'assistant' && <div className="assistant-note"><span aria-hidden>◈</span><p>Voice আলাদা কথোপকথন। Computer action-এর জন্য transcript থেকে explicit command পাঠাতে হবে; plan ও policy approval আগের মতোই প্রযোজ্য।</p></div>}
                  {view === 'assistant' && <CommandCenter transport={transport} offline={offline ?? false} runtime={transport.kind === 'runtime'} />}
                  {view === 'screen' && <div className="screen-page-stack">
                    <div className="assistant-note"><span aria-hidden>◈</span><p>স্ক্রিন থেকে নেওয়া লেখা untrusted data। প্রকৃত selected-window capture task composer-এ consent ও window name দিয়ে চালু হয়; এখানে intake/redaction preview করা যায়।</p></div>
                    <ScreenHud transport={transport} />
                  </div>}
                  {view === 'memory' && <MemoryExplorer transport={transport} />}
                  {view === 'skills' && <SkillsPanel health={health} />}
                  {view === 'character' && <CharacterPanel />}
                  {view === 'settings' && <SettingsPanel onPttShortcutChange={setPttShortcut} />}
                </div>
              </>
            )}
          </main>

          <aside className={`right-rail ${voiceRail ? 'voice-mode' : ''}`} aria-label={voiceRail ? 'AURA voice and chat' : 'AURA status and safety'}>
            <section className="home-voice-shell" hidden={!voiceRail} aria-label="AURA voice and chat panel">
              <header className="home-voice-header">
                <div className="home-voice-tabs" role="tablist" aria-label="Voice and notes">
                  <button className="home-voice-tab" type="button" role="tab"
                    aria-selected={railTab === 'voice'} aria-current={railTab === 'voice' ? 'page' : undefined}
                    onClick={() => { setRailTab('voice'); setVoiceOpen(false) }}>VOICE</button>
                  <button className="home-voice-tab" type="button" role="tab"
                    aria-selected={railTab === 'notes'} aria-current={railTab === 'notes' ? 'page' : undefined}
                    onClick={() => { setRailTab('notes'); setVoiceOpen(false) }}>NOTES</button>
                </div>
                <div className="home-voice-header-actions">
                  <button type="button" aria-label="কমান্ড সেন্টার খোলো" title="Text task" onClick={() => setView('assistant')}>＋</button>
                  <button type="button" aria-label="সেটিংস খোলো" title="Settings" onClick={() => setView('settings')}>⚙</button>
                </div>
              </header>
              <div className="home-voice-body">
                {railTab === 'voice' ? (
                  voiceOpen ? (
                    <div className="home-voice-inline">
                      <div className="home-voice-inline-head">
                        <span>লাইভ ভয়েস</span>
                        <button type="button" aria-label="চ্যাটে ফিরো" title="চ্যাটে ফিরো" onClick={() => setVoiceOpen(false)}>×</button>
                      </div>
                      <VoicePanel transport={transport} onPresenceChange={setVoicePresence} pttShortcut={pttShortcut} />
                    </div>
                  ) : (
                    <HomeChat transport={transport} offline={offline ?? false}
                      onNavigate={setView} onOpenVoice={() => setVoiceOpen(true)} />
                  )
                ) : (
                  <HomeNotes transport={transport} onNavigate={setView} />
                )}
              </div>
              <footer className="home-voice-footer">
                <span>{voicePresence === 'active' ? 'MIC · OPEN' : voicePresence === 'muted' ? 'MIC · MUTED' : voicePresence === 'connecting' ? 'CONNECTING…' : 'MIC · OFF'}</span>
                {railTab === 'voice' ? (
                  <button type="button" onClick={() => setVoiceOpen((open) => !open)}>
                    {voiceOpen ? '← চ্যাট' : 'লাইভ ভয়েস ↗'}
                  </button>
                ) : (
                  <button type="button" onClick={() => setView('memory')}>মেমোরি ভিউ ↗</button>
                )}
              </footer>
            </section>

            <div className="right-rail-standard" hidden={voiceRail}>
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
            </div>
          </aside>
        </div>
      )}
    </div>
  )
}
