/**
 * The update offer, as the contract describes it: verified by the runtime, installed by the
 * host, and refused outright when the signature does not hold.
 *
 * The UI never decides whether an offer is trustworthy — it displays the verdict the runtime
 * gave it. When the verdict is E_UPGRADE_REFUSED the only honest screen is "refused, nothing
 * was installed, the current version keeps running".
 */
import { useState } from 'react'
import type { Transport } from '../../lib/ipc'

export interface OfferView {
  version: string
  sha256: string
  signature: string
  notes_url?: string
}

interface Verdict {
  version: string
  current: string
  newer: boolean
  key_id: string
  installable: boolean
}

interface Props { transport: Transport }

export default function UpdateOffer({ transport }: Props) {
  const [offer, setOffer] = useState<OfferView | null>(null)
  const [verdict, setVerdict] = useState<Verdict | null>(null)
  const [error, setError] = useState<{ code: string; message?: string } | null>(null)
  const [raw, setRaw] = useState('')
  const [busy, setBusy] = useState(false)

  async function check() {
    setBusy(true); setError(null); setVerdict(null)
    let payload: OfferView
    try {
      payload = JSON.parse(raw)
    } catch {
      setBusy(false)
      setError({ code: 'E_SCHEMA_INVALID', message: 'অফারটি বৈধ JSON নয়' })
      return
    }
    const r = await transport.call<Verdict>('UpdateOffer', payload as unknown as Record<string, unknown>)
    setBusy(false)
    if (!r.ok) { setOffer(payload); setError(r.error ?? { code: 'E_UPGRADE_REFUSED' }); return }
    setOffer(payload); setVerdict(r.result ?? null)
  }

  const refused = error?.code === 'E_UPGRADE_REFUSED'

  return (
    <section className="card upd">
      <h2>আপডেট</h2>
      <p className="hint">
        সাইনড অফার ছাড়া কোনো আপডেট ইনস্টল হয় না। রানটাইম শুধু যাচাই করে — ইনস্টল করে হোস্ট।
      </p>
      <textarea rows={3} value={raw} placeholder='{"version":"1.2.0","sha256":"…","signature":"ed25519:…"}'
        onChange={(e) => setRaw(e.target.value)} />
      <div className="row">
        <button className="btn primary" onClick={check} disabled={busy || !raw.trim()}>
          {busy ? 'যাচাই হচ্ছে…' : 'অফার যাচাই করো'}
        </button>
      </div>

      {refused && (
        <div className="err" role="alert">
          <b>E_UPGRADE_REFUSED</b>
          <span>{error?.message ?? 'সিগনেচার মেলেনি — কিছুই ইনস্টল হয়নি, আগের ভার্সনই চলছে'}</span>
        </div>
      )}
      {error && !refused && (
        <div className="err" role="alert"><b>{error.code}</b><span>{error.message ?? ''}</span></div>
      )}

      {verdict && offer && (
        <div className="verdict-card">
          <p>
            <b>{verdict.version}</b> · বর্তমান <code>{verdict.current}</code> ·{' '}
            {verdict.newer ? 'নতুন ভার্সন আছে' : 'নতুন কিছু নেই'}
          </p>
          <p className="mono">key: {verdict.key_id} · sha256 {offer.sha256.slice(0, 16)}…</p>
          <p className="hint">
            {verdict.installable
              ? 'ইনস্টল করতে হোস্টের অনুমতি লাগবে'
              : 'এই বিল্ডে ইনস্টল বন্ধ (কোনো apply backend নেই) — শুধু যাচাই হয়েছে'}
          </p>
        </div>
      )}
    </section>
  )
}
