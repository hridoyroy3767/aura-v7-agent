/**
 * Team Chat / Activity / Worker — the Maya-style sub-agent console.
 *
 * The roster describes what each worker channel can do and how to drive it
 * (real commands run through the Agent chat + policy gate). The activity tab
 * lists real actions only — it pulls the runtime's health/task facts, never a
 * fabricated busy-worker stream.
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import type { Transport } from '../../lib/ipc'
import './team.css'

export interface TeamChatProps {
  transport: Transport
  main: ReactNode
}

type TeamTab = 'chat' | 'activity' | 'worker'

interface WorkerInfo {
  id: string
  name: string
  role: string
  how: string
  icon: string
}

const WORKERS: WorkerInfo[] = [
  { id: 'browser', name: 'BROWSER WORKER', role: 'ট্যাব, ওয়েব পড়া, সার্চ', how: '“ক্রোমে আবহাওয়া খোঁজো” — UserCommand দিয়ে', icon: '🌐' },
  { id: 'coder', name: 'CODER WORKER', role: 'ফাইল লেখা, পরিবর্তন', how: '“ফাইলে লিখো …” — plan + approval হয়ে', icon: '⌨' },
  { id: 'research', name: 'RESEARCH WORKER', role: 'সার্চ ও সংবাদ, citation সহ', how: '“এই বিষয়ে খোঁজো” — research layer চালু', icon: '🔎' },
  { id: 'messenger', name: 'MESSENGER WORKER', role: 'বার্তা খসড়া ও পাঠানো', how: '“খসড়া বানাও” — পাঠানোতে approval', icon: '✉' },
  { id: 'system', name: 'SYSTEM WORKER', role: 'পিসি নিয়ন্ত্রণ, সেটিংস', how: '“ওয়াইফাই চালু করো” — risk class অনুযায়ী', icon: '🖥' },
]

export default function TeamChat({ transport, main }: TeamChatProps) {
  const [tab, setTab] = useState<TeamTab>('chat')
  const [checks, setChecks] = useState<Record<string, unknown> | null>(null)
  const [alive, setAlive] = useState<boolean | null>(null)

  const load = useCallback(async () => {
    try {
      const reply = await transport.call<{ alive: boolean; checks: Record<string, unknown> }>('HealthProbe', { deep: true })
      if (reply.ok && reply.result) {
        setAlive(reply.result.alive)
        setChecks(reply.result.checks ?? {})
      } else { setAlive(false); setChecks(null) }
    } catch {
      setAlive(false); setChecks(null)
    }
  }, [transport])

  useEffect(() => { void load() }, [load])

  return (
    <section className="team" aria-label="AURA টিম কনসোল">
      <div className="team-tabs" role="tablist" aria-label="টিম ভিউ">
        <button role="tab" aria-selected={tab === 'chat'} className={tab === 'chat' ? 'active' : ''}
          onClick={() => setTab('chat')}>💬 এজেন্ট চ্যাট</button>
        <button role="tab" aria-selected={tab === 'activity'} className={tab === 'activity' ? 'active' : ''}
          onClick={() => setTab('activity')}>📜 অ্যাক্টিভিটি</button>
        <button role="tab" aria-selected={tab === 'worker'} className={tab === 'worker' ? 'active' : ''}
          onClick={() => setTab('worker')}>🤖 ওয়ার্কার</button>
      </div>

      {tab === 'chat' && <div className="team-main">{main}</div>}

      {tab === 'activity' && (
        <div className="team-panel" role="tabpanel" aria-label="অ্যাক্টিভিটি">
          <h3>রানটাইম অ্যাক্টিভিটি</h3>
          <p className="team-note">
            নিচে শুধু রানটাইমের প্রকৃত অবস্থা। কাজের ইতিহাস এজেন্ট চ্যাটের কথোপকথনে থাকে;
            এখানে বানানো কাজের তালিকা দেখানো হয় না।
          </p>
          <ul className="team-activity">
            <li><i className={alive === true ? 'ok' : alive === false ? 'down' : ''} />
              রানটাইম: {alive === null ? 'যাচাই হচ্ছে…' : alive ? 'সংযুক্ত ও সচল' : 'সংযুক্ত নয়'}</li>
            {checks && Object.entries(checks).map(([key, value]) => (
              <li key={key}><i className={value === true ? 'ok' : 'warn'} />{key}: {String(value)}</li>
            ))}
          </ul>
        </div>
      )}

      {tab === 'worker' && (
        <div className="team-panel" role="tabpanel" aria-label="ওয়ার্কার">
          <h3>সাব-এজেন্ট রোস্টার</h3>
          <p className="team-note">
            প্রতিটি ওয়ার্কার আসলে একই policy-gated runtime-এর একটি দক্ষতা — আলাদা কোনো
            ব্যাকগ্রাউন্ড প্রক্রিয়া নিজে থেকে চলে না। নিচের উদাহরণগুলো চ্যাটে বললেই চলবে।
          </p>
          <div className="team-roster">
            {WORKERS.map((worker) => (
              <article key={worker.id} className="team-worker" aria-label={worker.name}>
                <span className="team-worker-icon" aria-hidden>{worker.icon}</span>
                <div>
                  <h4>{worker.name}</h4>
                  <p>{worker.role}</p>
                  <small>চালানোর ধরন: {worker.how}</small>
                </div>
              </article>
            ))}
          </div>
        </div>
      )}
    </section>
  )
}
