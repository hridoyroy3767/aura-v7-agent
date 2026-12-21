/**
 * AURA OFFICE — the Maya-style isometric home board.
 *
 * Rooms are shortcuts into real views (files, tasks, system, memory, business,
 * phone); the status strip shows only what the runtime actually reported.
 */
import { useCallback, useEffect, useState } from 'react'
import type { MemoryItem, Transport } from '../../lib/ipc'
import type { HomeView } from '../../lib/views'
import type { CharacterSettings } from '../../lib/characters'
import { characterDisplayName, CHARACTERS } from '../../lib/characters'
import Dashboard from './Dashboard'
import './office.css'

export interface OfficeDashboardProps {
  transport: Transport
  offline: boolean
  safeMode: boolean
  character: CharacterSettings
  bossName: string
  agentName: string
  wakeWord: string
  onNavigate: (view: HomeView) => void
}

const ROOMS: { id: HomeView; label: string; sub: string; x: number; y: number; icon: string }[] = [
  { id: 'screen', label: 'স্ক্রিন রুম', sub: 'যা খোলা আছে', x: 60, y: 30, icon: '🖥' },
  { id: 'memory', label: 'মেমোরি কোর', sub: 'সিন্যাপস ও তথ্য', x: 250, y: 30, icon: '🧠' },
  { id: 'assistant', label: 'টাস্ক হল', sub: 'এজেন্ট ও ওয়ার্কার', x: 440, y: 30, icon: '⚡' },
  { id: 'business', label: 'বিজনেস কাউন্টার', sub: 'দোকান ও হিসাব', x: 60, y: 190, icon: '🏪' },
  { id: 'phone', label: 'ফোন ডক', sub: 'কল ও লিংক', x: 250, y: 190, icon: '📞' },
  { id: 'plugins', label: 'প্লাগইন গ্যারেজ', sub: 'MCP ও এক্সটেনশন', x: 440, y: 190, icon: '🧩' },
]

/** Bengali digits for the Bangla UI — 3 becomes ৩. */
function bn(n: number): string {
  return String(n).replace(/[0-9]/g, (d) => '০১২৩৪৫৬৭৮৯'.charAt(Number(d)))
}

export default function OfficeDashboard({
  transport, offline, safeMode, character, bossName, agentName, wakeWord, onNavigate,
}: OfficeDashboardProps) {
  const [memoryCount, setMemoryCount] = useState<number | null>(null)
  const [factCount, setFactCount] = useState<number | null>(null)
  const [memoryDown, setMemoryDown] = useState(false)
  const [now, setNow] = useState(() => new Date())

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 30_000)
    return () => window.clearInterval(timer)
  }, [])

  const loadMemory = useCallback(async () => {
    try {
      const reply = await transport.call<{ items?: MemoryItem[] }>('MemoryManage', { action: 'list' })
      if (!reply.ok || !reply.result) { setMemoryDown(true); setMemoryCount(null); setFactCount(null); return }
      const items = reply.result.items ?? []
      setMemoryDown(false)
      setMemoryCount(items.length)
      setFactCount(items.filter((item) => item.kind === 'fact').length)
    } catch {
      setMemoryDown(true)
      setMemoryCount(null)
      setFactCount(null)
    }
  }, [transport])

  useEffect(() => { void loadMemory() }, [loadMemory])

  const displayName = characterDisplayName(character)
  const charMeta = CHARACTERS[character.characterId]
  const greeting = (() => {
    const hour = now.getHours()
    const part = hour < 5 ? 'গভীর রাত' : hour < 12 ? 'সকাল' : hour < 16 ? 'দুপুর' : hour < 19 ? 'বিকেল' : 'সন্ধ্যা'
    return `${part} ভালো হোক${bossName ? `, ${bossName}` : ''}`
  })()
  const clock = new Intl.DateTimeFormat('bn-BD', { hour: '2-digit', minute: '2-digit', weekday: 'long' }).format(now)

  return (
    <section className="office" aria-labelledby="office-title">
      <header className="office-head">
        <div>
          <p className="office-eyebrow">AURA OFFICE · {displayName}</p>
          <h2 id="office-title" className="office-title">{greeting}</h2>
          <p className="office-sub">{agentName} সবকিছু দেখছে — ঘরে ক্লিক করলে সেই কাজের জায়গায় যাবে।</p>
        </div>
        <div className="office-clock" aria-label={`এখন ${clock}`}>
          <b>{clock.split(' ').slice(0, 2).join(' · ')}</b>
          <span className={`office-mood ${safeMode ? 'mood-safe' : 'mood-ready'}`}>
            <i />{safeMode ? 'SAFE MODE' : offline ? 'DEMO মোড' : 'সচল'}
          </span>
        </div>
      </header>

      <div className="office-board" role="group" aria-label="AURA OFFICE ঘরসমূহ">
        <svg className="office-iso" viewBox="0 0 640 360" aria-hidden>
          <defs>
            <linearGradient id="office-floor" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0" stopColor="#0e1b33" /><stop offset="1" stopColor="#0a1226" />
            </linearGradient>
            <linearGradient id="office-glow" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stopColor="#22d3ee" stopOpacity=".35" /><stop offset="1" stopColor="#7c5cfc" stopOpacity=".2" />
            </linearGradient>
          </defs>
          <rect x="10" y="10" width="620" height="340" rx="18" fill="url(#office-floor)" stroke="rgba(148,163,184,.14)" />
          <path d="M10 180 H630 M220 10 V350 M410 10 V350" stroke="rgba(103,232,249,.08)" strokeWidth="1" />
          <rect x="10" y="10" width="620" height="340" rx="18" fill="url(#office-glow)" opacity=".25" />
          <circle cx="586" cy="42" r="10" fill="#34d399" opacity=".8" />
          <circle cx="586" cy="42" r="18" fill="none" stroke="#34d399" opacity=".25" />
          <text x="20" y="345" fill="#475569" fontSize="11">AURA OFFICE · v8</text>
        </svg>
        <div className="office-rooms">
          {ROOMS.map((room) => (
            <button key={room.id} type="button" className="office-room"
              style={{ left: `${(room.x / 640) * 100}%`, top: `${(room.y / 360) * 100}%` }}
              onClick={() => onNavigate(room.id)}>
              <span className="office-room-icon" aria-hidden>{room.icon}</span>
              <b>{room.label}</b>
              <small>{room.sub}</small>
            </button>
          ))}
        </div>
      </div>

        <div className="office-strip">
        <div className="office-stat" aria-label="মেমোরি পরিসংখ্যান">
          <span>মেমোরি</span>
          <b>{memoryDown ? 'লোড ব্যর্থ' : memoryCount === null ? '…' : `${bn(memoryCount)} টি`}</b>
          <small>{factCount === null ? '' : `তথ্য ${bn(factCount)} · সিন্যাপস ${bn(memoryCount ?? 0)}`}</small>
        </div>
        <div className="office-stat" aria-label="পার্সোনা">
          <span>পার্সোনা</span>
          <b style={{ color: charMeta.accent }}>{displayName}</b>
          <small>{character.voiceName}</small>
        </div>
        <div className="office-stat" aria-label="Wake word">
          <span>ডাকার শব্দ</span>
          <b>“{wakeWord}”</b>
          <small>শোনার মোড সেটিংসে</small>
        </div>
        <button className="office-stat office-quick" type="button" onClick={() => onNavigate('settings')}>
          <span>দ্রুত</span>
          <b>সেটিংস →</b>
          <small>রূপ · গলা · সচেতনতা</small>
        </button>
      </div>

      <div className="office-monitor">
        <h3>সিস্টেম মনিটর</h3>
        <Dashboard transport={transport} offline={offline} />
      </div>

      <aside className="office-proactive" aria-label="প্রোঅ্যাক্টিভ সচেতনতা">
        <h3>👀 যা যা AURA নিজে করতে পারে</h3>
        <ul>
          <li>নির্ধারিত সময়ে নিজে থেকে স্ট্যাটাস বলা</li>
          <li>খোলা অ্যাপ দেখে প্রাসঙ্গিক সহায়তা অফার</li>
          <li>দোকানের ফোন-কল ও অর্ডার মনে করিয়ে দেওয়া</li>
          <li>ক্যামেরা/স্ক্রিন-সচেতনতা — সেটিংসে চালু করতে হবে, আগে থেকে শোনে না</li>
        </ul>
      </aside>
    </section>
  )
}
