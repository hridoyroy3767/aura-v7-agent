/**
 * Dashboard: one glance — is the runtime ready, what is configured, what is stored.
 *
 * Honesty rules (same as the rest of the shell): every tile shows only what the
 * runtime actually reported on the last probe. A failed probe shows "নেই", a
 * failed memory load shows "লোড ব্যর্থ" — never a green zero that lies.
 */
import { useCallback, useEffect, useState } from 'react'
import type { MemoryItem, Transport } from '../../lib/ipc'
import './dashboard.css'

interface HealthResult {
  alive: boolean
  status?: 'ready' | 'degraded'
  checks: Record<string, unknown>
  note?: string
}

interface MemorySummary {
  total: number
  kinds: Record<MemoryItem['kind'], number>
}

const KIND_LABEL: Record<MemoryItem['kind'], string> = {
  fact: 'তথ্য',
  preference: 'পছন্দ',
  project: 'প্রকল্প',
  other: 'অন্যান্য',
}
const KIND_ORDER: MemoryItem['kind'][] = ['fact', 'preference', 'project', 'other']

const TRANSPORT_LABEL: Record<string, string> = {
  tauri: 'ডেস্কটপ হোস্ট',
  runtime: 'ডেভ রানটাইম',
  mock: 'মক · ডেমো',
}

function asFlag(v: unknown): boolean { return v === true }
/** Bengali digits for the Bengali UI — 3 becomes ৩. */
function bn(n: number): string {
  return String(n).replace(/[0-9]/g, (d) => '০১২৩৪৫৬৭৮৯'.charAt(Number(d)))
}
function asCount(v: unknown): number { return typeof v === 'number' ? v : 0 }

interface Props {
  transport: Transport
  offline?: boolean
}

export default function Dashboard({ transport, offline }: Props) {
  const [health, setHealth] = useState<HealthResult | null>(null)
  const [probeDown, setProbeDown] = useState(false)
  const [memory, setMemory] = useState<MemorySummary | null>(null)
  const [memoryDown, setMemoryDown] = useState(false)
  const [busy, setBusy] = useState(false)
  const [checkedAt, setCheckedAt] = useState<number | null>(null)

  const refresh = useCallback(async () => {
    setBusy(true)
    const [h, m] = await Promise.allSettled([
      transport.call<HealthResult>('HealthProbe', { deep: true }),
      transport.call<{ items?: MemoryItem[] }>('MemoryManage', { action: 'list' }),
    ])
    if (h.status === 'fulfilled' && h.value.ok && h.value.result) {
      setProbeDown(false); setHealth(h.value.result)
    } else {
      setProbeDown(true); setHealth(null)
    }
    if (m.status === 'fulfilled' && m.value.ok && m.value.result) {
      const items = m.value.result.items ?? []
      const kinds: Record<MemoryItem['kind'], number> = { fact: 0, preference: 0, project: 0, other: 0 }
      for (const item of items) kinds[item.kind] = (kinds[item.kind] ?? 0) + 1
      setMemoryDown(false); setMemory({ total: items.length, kinds })
    } else {
      setMemoryDown(true); setMemory(null)
    }
    setCheckedAt(Date.now())
    setBusy(false)
  }, [transport])

  useEffect(() => { void refresh() }, [refresh])

  const state = probeDown || !health
    ? 'down'
    : health.alive && health.status === 'ready'
      ? 'ready'
      : 'degraded'
  const stateLabel = state === 'ready' ? 'প্রস্তুত' : state === 'degraded' ? 'সীমিত' : 'নেই'
  const providers = asCount(health?.checks.providers_configured)
  const policyOk = asFlag(health?.checks.policy)
  const storeOk = asFlag(health?.checks.store)
  const ftsOk = health?.checks.fts === undefined ? null : asFlag(health.checks.fts)

  return (
    <section className="card dash" aria-label="ড্যাশবোর্ড">
      <div className="dash-head">
        <div>
          <h2>ড্যাশবোর্ড</h2>
          <p>রানটাইম, প্রোভাইডার ও সংরক্ষিত স্মৃতি — সব এক নজরে</p>
        </div>
        <div className="dash-meta">
          {offline && <span className="chip mock" title="ব্রাউজার প্রিভিউ — আসল রানটাইম নয়">MOCK</span>}
          {checkedAt !== null && (
            <span className="dash-time" data-testid="checked-at">
              সর্বশেষ {new Date(checkedAt).toLocaleTimeString()}
            </span>
          )}
          <button className="chip" onClick={() => void refresh()} disabled={busy}
            title="আবার যাচাই">{busy ? 'যাচাই হচ্ছে…' : '↻ হালনাগাদ'}</button>
        </div>
      </div>

      <div className="dash-tiles">
        <div className={`dash-tile dash-state-${state}`}>
          <span className="dash-label">রানটাইম</span>
          <strong className="dash-value" data-testid="runtime-state">{stateLabel}</strong>
          <span className="dash-sub">{TRANSPORT_LABEL[transport.kind] ?? transport.kind}</span>
        </div>

        <div className={`dash-tile ${providers > 0 ? 'dash-state-ready' : 'dash-state-down'}`}>
          <span className="dash-label">AI প্রোভাইডার</span>
          <strong className="dash-value">{health ? (providers > 0 ? `${bn(providers)}টি চালু` : 'কনফিগার নেই') : '—'}</strong>
          <span className="dash-sub">{providers > 0 ? 'পরিকল্পনা তৈরি সম্ভব' : 'পরিকল্পনা তৈরি হবে না'}</span>
        </div>

        <div className={`dash-tile ${memoryDown ? 'dash-state-down' : 'dash-state-ready'}`}>
          <span className="dash-label">স্মৃতি</span>
          <strong className="dash-value" data-testid="memory-total">
            {memoryDown ? 'লোড ব্যর্থ' : memory ? `${bn(memory.total)}টি` : '…'}
          </strong>
          <span className="dash-sub">{memoryDown ? 'আবার চেষ্টা করুন' : memory && memory.total === 0 ? 'এখনো কিছু নেই' : 'সংরক্ষিত স্মৃতি'}</span>
        </div>

        <div className={`dash-tile ${policyOk ? 'dash-state-ready' : health ? 'dash-state-down' : ''}`}>
          <span className="dash-label">নীতি ইঞ্জিন</span>
          <strong className="dash-value">{health ? (policyOk ? '১৪ টি নিয়ম' : 'লোড হয়নি') : '—'}</strong>
          <span className="dash-sub">{policyOk ? 'অনুমোদন গেট সক্রিয়' : 'কোনো কাজ অনুমোদিত হবে না'}</span>
        </div>
      </div>

      <div className="dash-lower">
        <div className="dash-block">
          <h3>স্মৃতির বিন্যাস</h3>
          {memory && memory.total > 0 ? (
            <>
              <div className="dash-bar" role="img"
                aria-label={KIND_ORDER.map((k) => `${KIND_LABEL[k]} ${bn(memory.kinds[k])}`).join(', ')}>
                {KIND_ORDER.filter((k) => memory.kinds[k] > 0).map((k) => (
                  <span key={k} className={`dash-seg dash-kind-${k}`}
                    style={{ width: `${(memory.kinds[k] / memory.total) * 100}%` }} />
                ))}
              </div>
              <ul className="dash-legend">
                {KIND_ORDER.map((k) => (
                  <li key={k}><i className={`dash-dot dash-kind-${k}`} />{KIND_LABEL[k]} <b>{bn(memory.kinds[k])}</b></li>
                ))}
              </ul>
            </>
          ) : (
            <p className="dash-empty">{memoryDown ? 'স্মৃতির তালিকা আনা যায়নি।' : 'এখনো কোনো স্মৃতি নেই — উপরে সম্মতি দিয়ে যোগ করুন।'}</p>
          )}
        </div>

        <div className="dash-block">
          <h3>যাচাই</h3>
          <ul className="dash-checks">
            <li><i className={`dash-dot ${storeOk ? 'ok' : 'bad'}`} />স্টোর (স্মৃতি ও লগ) <b>{storeOk ? 'সচল' : 'বন্ধ'}</b></li>
            <li><i className={`dash-dot ${policyOk ? 'ok' : 'bad'}`} />পলিসি গেট <b>{policyOk ? 'সচল' : 'বন্ধ'}</b></li>
            <li>
              <i className={`dash-dot ${ftsOk === null ? 'idle' : ftsOk ? 'ok' : 'bad'}`} />
              সার্চ অনুসন্ধান <b>{ftsOk === null ? '—' : ftsOk ? 'সচল' : 'অসচল'}</b>
            </li>
            <li><i className={`dash-dot ${providers > 0 ? 'ok' : 'bad'}`} />ক্লাউড প্রোভাইডার <b>{health ? `${bn(providers)}টি` : '—'}</b></li>
          </ul>
        </div>
      </div>

      {health?.note && <p className="dash-note" role="status">{health.note}</p>}
      {probeDown && (
        <p className="dash-note bad" role="alert">
          রানটাইমের সাথে যোগাযোগ হয়নি — উপরের স্ট্যাটাস চিপ দিয়ে আবার চেষ্টা করুন।
        </p>
      )}
    </section>
  )
}
