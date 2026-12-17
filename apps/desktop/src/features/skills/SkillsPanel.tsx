import './skills.css'

interface HealthSnapshot {
  alive: boolean
  checks: Record<string, unknown>
}
interface Props { health: HealthSnapshot | null }

type FeatureState = 'ready' | 'needs-setup' | 'platform' | 'planned'
interface Feature {
  id: string
  name: string
  description: string
  state: FeatureState
  marker: string
}

const PARITY_GAPS: Feature[] = [
  { id: 'presence', name: 'Persistent animated character', description: 'In-workspace avatar state ও opt-in always-on-top desktop orb আছে; expressive face/body rig বা speech-synced lips এখনো নেই।', state: 'needs-setup', marker: 'PRESENCE' },
  { id: 'ptt', name: 'Global push-to-talk + overlay', description: 'Desktop Settings-এ allowlisted global shortcut বেছে নাও; active, consented voice session-এ hold-to-talk, release-to-mute. Shortcut session শুরু করে না এবং app বন্ধ হলে unregister হয়।', state: 'needs-setup', marker: 'VOICE' },
  { id: 'brief', name: 'Daily web brief', description: 'Memory-ভিত্তিক scheduled web search ও প্রতিদিনের picks তৈরি করার pipeline নেই।', state: 'planned', marker: 'WORLD' },
  { id: 'remote', name: 'Phone remote', description: 'Desktop-এর একই session/voice-এ যুক্ত mobile companion এই build-এ নেই।', state: 'planned', marker: 'REMOTE' },
]

export default function SkillsPanel({ health }: Props) {
  const providers = typeof health?.checks.providers_configured === 'number' ? health.checks.providers_configured : 0
  const storeReady = health?.checks.store === true
  const taskReady = health?.alive === true && providers > 0
  const current: Feature[] = [
    {
      id: 'plan', name: 'পরিকল্পনা ও অনুমোদন',
      description: 'এজেন্ট আগে typed plan দেখায়; risky action policy gate ও দরকার হলে আপনার confirmation ছাড়া চলে না।',
      state: taskReady ? 'ready' : health?.alive ? 'needs-setup' : 'platform', marker: '01',
    },
    {
      id: 'screen', name: 'নির্বাচিত window-এর context',
      description: 'প্রতি request-এ explicit consent ও window name লাগে। Captured/OCR text untrusted data হিসেবে ধরা হয়।',
      state: 'platform', marker: '02',
    },
    {
      id: 'memory', name: 'ব্যবহারকারী-নিয়ন্ত্রিত memory',
      description: 'আপনি যোগ, edit, export বা delete করেন; কোনো memory নিজে থেকে plan-এ ঢোকে না।',
      state: storeReady ? 'ready' : 'platform', marker: '03',
    },
    {
      id: 'voice', name: 'Live voice conversation',
      description: 'Gemini Live voice চালু করা যায়; transcript থেকে computer task পাঠাতে আলাদা explicit action লাগে।',
      state: 'platform', marker: '04',
    },
  ]
  const stateText: Record<FeatureState, string> = {
    ready: 'প্রস্তুত', 'needs-setup': 'সেটআপ দরকার', platform: 'শর্তসাপেক্ষ', planned: 'এখনো নেই',
  }

  return (
    <section className="skills-page" aria-labelledby="skills-title">
      <header className="skills-page-head">
        <p className="skills-eyebrow">SYSTEM CORE · CAPABILITY MAP</p>
        <h2 id="skills-title">দক্ষতা ও ক্ষমতা</h2>
        <p>যা সত্যিই wired আছে, যা setup চায়, আর Stonic reference-এ দেখা গেলেও AURA-তে এখনো তৈরি হয়নি—স্পষ্ট করে আলাদা করা হয়েছে।</p>
      </header>
      <section className="skills-section" aria-labelledby="current-capabilities">
        <div className="skills-section-title"><div><span className="skills-kicker">AURA · CURRENT BUILD</span><h3 id="current-capabilities">এখন যা আছে</h3></div><span>{providers} provider configured</span></div>
        <div className="skills-grid">
          {current.map((item) => (
            <article key={item.id} className={`skill-card state-${item.state}`}>
              <div className="skill-card-top"><span className="skill-marker">{item.marker}</span><span className={`skill-state state-${item.state}`}>{stateText[item.state]}</span></div>
              <h4>{item.name}</h4><p>{item.description}</p>
            </article>
          ))}
        </div>
      </section>
      <section className="skills-section skills-roadmap" aria-labelledby="reference-gaps">
        <div className="skills-section-title"><div><span className="skills-kicker">REFERENCE PARITY · HONEST STATUS</span><h3 id="reference-gaps">Stonic reference: AURA-র status ও বাকি অংশ</h3></div><span className="roadmap-count">04 items</span></div>
        <div className="skills-roadmap-list">
          {PARITY_GAPS.map((item) => (
            <article key={item.id} className="skills-roadmap-item">
              <span className="skills-roadmap-marker">{item.marker}</span>
              <div><h4>{item.name}</h4><p>{item.description}</p></div>
              <span className={`skill-state state-${item.state}`}>{stateText[item.state]}</span>
            </article>
          ))}
        </div>
      </section>
      <p className="skills-honesty"><span aria-hidden>◈</span> “প্রস্তুত” মানে local health snapshot-এ প্রাসঙ্গিক অংশ সচল। এটি কোনো action সফল হওয়ার নিশ্চয়তা নয়; প্রতিটি request-এর ফল আলাদাভাবে দেখানো হবে।</p>
    </section>
  )
}
