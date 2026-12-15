/**
 * The most important screen in the app.
 *
 * Contract (ADR-006): an approval card must show the *exact* payload — recipient, path, bytes —
 * not a summary that hides them. If the user cannot see what will happen, "approve" means nothing.
 *
 * It also shows a countdown, because an approval that silently expires is worse than one that
 * never appeared: the user would believe the action ran.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ApprovalView } from '../../lib/ipc'
import { expiresAtMs } from '../../lib/ipc'

const RISK_LABEL: Record<string, string> = {
  R0: 'শুধু পড়া', R1: 'ফেরানো যায়', R2: 'লোকাল পরিবর্তন',
  R3: 'ধ্বংসাত্মক', R4: 'বাইরে প্রভাব', R5: 'নিষিদ্ধ',
}

interface Props {
  approval: ApprovalView
  index: number
  total: number
  onDecide: (id: string, decision: 'approve' | 'reject') => void
  offline?: boolean
}

function useCountdown(deadline: number): { left: number; expired: boolean } {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(t)
  }, [])
  const left = Math.max(0, Math.round((deadline - now) / 1000))
  return { left, expired: left <= 0 }
}

/** Exact payload rendering: every key, its value, and whether it is the risky part. */
function PayloadTable({ args }: { args: Record<string, unknown> }) {
  const entries = Object.entries(args)
  return (
    <table className="payload">
      <thead>
        <tr><th>ফিল্ড</th><th>যা ঘটবে — হুবহু</th></tr>
      </thead>
      <tbody>
        {entries.map(([k, v]) => {
          const risky = k === 'path' || k === 'target' || k === 'content'
          return (
            <tr key={k} className={risky ? 'risky' : ''}>
              <td className="k">{k}</td>
              <td className="v"><code>{typeof v === 'string' ? v : JSON.stringify(v)}</code></td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

export default function ApprovalCard({ approval, index, total, onDecide, offline }: Props) {
  const deadlineMs = expiresAtMs(approval.expires_at)
  const { left, expired } = useCountdown(deadlineMs)
  const [busy, setBusy] = useState(false)
  const [acknowledged, setAcknowledged] = useState(false)
  const firstBtn = useRef<HTMLButtonElement>(null)

  useEffect(() => { firstBtn.current?.focus() }, [])

  const cls = approval.risk_class
  const destructive = cls === 'R3' || cls === 'R4'
  const summary = useMemo(() => {
    const target = String(approval.args.target ?? approval.args.path ?? '')
    const name = String(approval.args.name ?? '')
    const win = String(approval.args.window ?? '')
    switch (approval.verb) {
      case 'send_message': return `${target || 'ড্রাফট'} — মেসেজ পাঠানো হবে`
      case 'submit_form': return 'ফর্ম জমা দেবে — এটা আর ফেরানো যাবে না'
      case 'trash': return `${target} ট্র্যাশে যাবে (ফেরানো যাবে)`
      case 'write_file': return `${target} লেখা হবে`
      case 'click_element': return `${win} উইন্ডোতে "${name}" ক্লিক হবে`
      case 'set_value': return `${win} উইন্ডোতে "${name}" ফিল্ডে লেখা হবে`
      case 'fill_form': return 'ফর্মের ফিল্ড ভরা হবে (জমা নয়)'
      default: return `${approval.verb} চালানো হবে`
    }
  }, [approval])

  function decide(d: 'approve' | 'reject') {
    if (busy) return
    setBusy(true)
    onDecide(approval.approval_id, d)
  }

  return (
    <section className="card approval" style={{ ['--rc' as string]: `var(--${cls.toLowerCase()})` }}>
      <header>
        <span className="pill" data-cls={cls}>{cls} · {RISK_LABEL[cls] ?? cls}</span>
        <span className="stepno">ধাপ {index + 1} / {total}</span>
        {offline && <span className="pill warn">MOCK</span>}
        <span className={'countdown' + (left <= 20 ? ' hot' : '') + (expired ? ' dead' : '')}>
          {expired ? 'মেয়াদ শেষ' : `${left}s`}
        </span>
      </header>

      <h2>{summary}</h2>
      <p className="verb"><code>{approval.verb}</code> · <span className="scope">{approval.risk_class === 'R4' ? 'external' : approval.risk_class === 'R3' ? 'local-destructive' : 'local-modify'}</span></p>

      <PayloadTable args={approval.args} />

      <p className="consequence">
        {destructive
          ? '⚠ এই কাজটা করার পর ফেরানো কষ্টকর। নিশ্চিত হলে টিক দাও।'
          : 'এটা পেলোডের হুবহু হ্যাশে বাঁধা — তুমি যা দেখছো, ঠিক সেটাই চলবে।'}
      </p>

      {destructive && (
        <label className="ack">
          <input type="checkbox" checked={acknowledged} onChange={(e) => setAcknowledged(e.target.checked)} />
          <span>আমি পড়েছি — উপরের টার্গেট ও কনটেন্ট ঠিক আছে</span>
        </label>
      )}

      <div className="actions">
        <button
          ref={firstBtn}
          className="btn primary"
          disabled={busy || expired || (destructive && !acknowledged)}
          onClick={() => decide('approve')}
        >
          {busy ? '…' : expired ? 'মেয়াদ শেষ' : 'হ্যাঁ, চালাও'}
        </button>
        <button className="btn ghost" disabled={busy} onClick={() => decide('reject')}>
          না, বাতিল করো
        </button>
      </div>
      <p className="foot">
        অনুমোদন একবারই ব্যবহার হয় · {new Date(deadlineMs).toLocaleTimeString('bn-BD')} পর্যন্ত বৈধ
      </p>
    </section>
  )
}
