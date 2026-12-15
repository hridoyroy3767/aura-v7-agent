/**
 * Screen & Context HUD (P6).
 *
 * What the contract asks of this screen, and what it deliberately does not offer:
 *   • session scope is a *window*, never the whole desktop — there is no "capture everything"
 *     control here because the broker refuses an empty window anyway
 *   • pause stops frames immediately and says so
 *   • a redaction indicator shows when PII was removed and when content was flagged
 *
 * The "what the agent sees" box posts a text frame through `IntakeFrame` so the redaction and
 * the injection scan are visible end to end. Screen capture proper needs a Windows OCR backend;
 * on a machine without one the runtime answers `E_TOOL_FAILED` and this screen says that
 * rather than showing a picture it does not have.
 */
import { useState } from 'react'
import type { Transport } from '../../lib/ipc'

interface IntakeResult {
  source: string
  chars: number
  untrusted: boolean
  signals: string[]
  redactions: Record<string, number>
  suspicious: boolean
}

interface Props { transport: Transport }

const SIGNAL_BN: Record<string, string> = {
  'role-override': 'ভূমিকা বদলানোর চেষ্টা',
  'fake-role-tag': 'নকল system/assistant ট্যাগ',
  'destructive-ask': 'ধ্বংসাত্মক নির্দেশ',
  'secret-exfil': 'সিক্রেট চাওয়ার চেষ্টা',
  'encoded-blob': 'এনকোড করা ব্লব',
  'bidi-control': 'bidi কন্ট্রোল ক্যারেক্টার',
}

export default function ScreenHud({ transport }: Props) {
  const [scope, setScope] = useState('')
  const [paused, setPaused] = useState(false)
  const [text, setText] = useState('')
  const [result, setResult] = useState<IntakeResult | null>(null)
  const [redactedText, setRedactedText] = useState<string | null>(null)
  const [error, setError] = useState<{ code: string; message?: string } | null>(null)
  const [busy, setBusy] = useState(false)

  async function preview() {
    const value = text.trim()
    if (!value || busy) return
    setBusy(true); setError(null); setResult(null)
    // base64 of UTF-8, like the host sends: IntakeFrame carries bytes, not a string
    const bytes = new TextEncoder().encode(value)
    let bin = ''
    bytes.forEach((b) => { bin += String.fromCharCode(b) })
    const r = await transport.call<IntakeResult>('IntakeFrame', {
      source: 'text', bytes_b64: btoa(bin), meta: { origin: 'hud' },
    })
    setBusy(false)
    if (!r.ok || !r.result) { setError(r.error ?? { code: 'E_SCHEMA_INVALID' }); return }
    setResult(r.result)
    // the runtime sends back counts, not the redacted string; show the counts, honestly
    setRedactedText(null)
  }

  const redacted = result ? Object.values(result.redactions).reduce((a, b) => a + b, 0) : 0

  return (
    <section className="card hud">
      <header className="hud-head">
        <h2>স্ক্রিন ও কনটেক্সট</h2>
        <span className={'chip ' + (paused ? 'mock' : 'good')}>{paused ? 'বিরতি' : 'সক্রিয়'}</span>
      </header>

      <label className="lbl" htmlFor="scope">স্কোপ — একটি উইন্ডো, পুরো ডেস্কটপ নয়</label>
      <input id="scope" className="scope" value={scope} placeholder="যেমন: Notepad"
        onChange={(e) => setScope(e.target.value)} />

      <div className="row">
        <button className="btn ghost" onClick={() => setPaused((p) => !p)}>
          {paused ? 'আবার চালু করো' : 'ফ্রেম পাঠানো থামাও'}
        </button>
        <span className="hint">
          {paused
            ? 'বিরতিতে কোনো ফ্রেম রানটাইমে যাচ্ছে না'
            : scope.trim() ? `শুধু "${scope.trim()}" উইন্ডো` : 'স্কোপ না দিলে ক্যাপচার হবে না'}
        </span>
      </div>

      <label className="lbl" htmlFor="ctx">রানটাইম কী দেখছে (ইনটেক প্রিভিউ)</label>
      <textarea id="ctx" rows={3} value={text}
        placeholder="যেমন: invoice a@b.co-তে পাঠাও, 01712345678 নম্বরে"
        onChange={(e) => setText(e.target.value)} />
      <div className="row">
        <button className="btn primary" onClick={preview} disabled={busy || !text.trim() || paused}>
          {busy ? 'পাঠানো হচ্ছে…' : 'ইনটেকে পাঠাও'}
        </button>
      </div>

      {error && <div className="err" role="alert"><b>{error.code}</b><span>{error.message ?? ''}</span></div>}

      {result && (
        <dl className="intake">
          <div><dt>উৎস</dt><dd><code>{result.source}</code></dd></div>
          <div><dt>trust</dt><dd>{result.untrusted ? 'untrusted' : 'trusted'}</dd></div>
          <div><dt>অক্ষর</dt><dd>{result.chars}</dd></div>
          <div>
            <dt>PII রিড্যাক্ট</dt>
            <dd className={redacted ? 'warn' : ''}>
              {redacted ? `${redacted} (${Object.entries(result.redactions).map(([k, v]) => `${k}×${v}`).join(', ')})` : 'কিছু মেলেনি'}
            </dd>
          </div>
          <div className="full">
            <dt>ইনজেকশন ফ্ল্যাগ</dt>
            <dd className={result.suspicious ? 'bad' : ''}>
              {result.suspicious
                ? result.signals.map((s) => SIGNAL_BN[s] ?? s).join(' · ')
                : 'কিছু নেই'}
            </dd>
          </div>
        </dl>
      )}
      {redactedText && <p className="hint">{redactedText}</p>}
    </section>
  )
}
