import { useCallback, useEffect, useState } from 'react'
import type { MemoryItem, MemoryManageResult, Transport } from '../../lib/ipc'
import './memory.css'

interface Props { transport: Transport }
const KINDS: { id: MemoryItem['kind']; label: string }[] = [
  { id: 'fact', label: 'তথ্য' }, { id: 'preference', label: 'পছন্দ' },
  { id: 'project', label: 'প্রকল্প' }, { id: 'other', label: 'অন্যান্য' },
]

export default function MemoryExplorer({ transport }: Props) {
  const [items, setItems] = useState<MemoryItem[]>([])
  const [query, setQuery] = useState('')
  const [text, setText] = useState('')
  const [kind, setKind] = useState<MemoryItem['kind']>('fact')
  const [editing, setEditing] = useState<string | null>(null)
  const [pendingDelete, setPendingDelete] = useState<string | null>(null)
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async (term = '') => {
    setBusy(true); setError(null)
    const r = await transport.call<MemoryManageResult>('MemoryManage',
      term.trim() ? { action: 'search', query: term.trim() } : { action: 'list' })
    setBusy(false)
    if (!r.ok) { setError(r.error?.message ?? r.error?.code ?? 'মেমোরি লোড করা যায়নি'); return }
    setItems(r.result?.items ?? [])
  }, [transport])

  useEffect(() => { void load() }, [load])

  function resetForm() {
    setText(''); setKind('fact'); setEditing(null); setConsent(false); setPendingDelete(null)
  }

  async function save() {
    if (!consent || !text.trim() || busy) return
    setBusy(true); setError(null)
    const r = await transport.call<MemoryManageResult>('MemoryManage', editing
      ? { action: 'edit', memory_id: editing, text: text.trim(), kind, consent: true }
      : { action: 'remember', text: text.trim(), kind, consent: true })
    setBusy(false)
    if (!r.ok) { setError(r.error?.message ?? r.error?.code ?? 'মেমোরি সংরক্ষণ করা যায়নি'); return }
    resetForm()
    await load(query)
  }

  async function forget() {
    if (!pendingDelete || !consent || busy) return
    setBusy(true); setError(null)
    const r = await transport.call<MemoryManageResult>('MemoryManage',
      { action: 'forget', memory_id: pendingDelete, consent: true })
    setBusy(false)
    if (!r.ok) { setError(r.error?.message ?? r.error?.code ?? 'মেমোরি মোছা যায়নি'); return }
    resetForm()
    await load(query)
  }

  function beginEdit(item: MemoryItem) {
    setEditing(item.id); setPendingDelete(null); setText(item.text); setKind(item.kind); setConsent(false)
  }

  function exportJson() {
    // P4 gate: the user can export what they can see. Read-only, no consent needed —
    // it never leaves the machine except as a file the user asked for.
    if (items.length === 0) return
    const payload = {
      format: 'aura-memory-export',
      version: 1,
      exported_at: new Date().toISOString(),
      count: items.length,
      items: items.map((item) => ({
        id: item.id, text: item.text, kind: item.kind,
        provenance: item.provenance, created_at: item.created_at,
      })),
    }
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = 'aura-memory-export.json'
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    URL.revokeObjectURL(url)
  }

  return (
    <section className="card memory" aria-labelledby="memory-title">
      <header className="memory-head">
        <div>
          <h2 id="memory-title">মেমোরি এক্সপ্লোরার</h2>
          <p>এখানে রাখা তথ্য আপনি নিজে যোগ, বদল বা মুছবেন। কোনো স্মৃতি নিজে থেকে প্ল্যানে ঢোকে না।</p>
        </div>
        <span className="memory-chip">স্পষ্ট সম্মতি</span>
      </header>

      <form className="memory-search" onSubmit={(e) => { e.preventDefault(); void load(query) }}>
        <label className="sr-only" htmlFor="memory-search">স্মৃতি খুঁজুন</label>
        <input id="memory-search" value={query} onChange={(e) => setQuery(e.target.value)}
          placeholder="স্মৃতিতে খুঁজুন…" maxLength={200} />
        <button type="submit" disabled={busy}>খুঁজুন</button>
        <button type="button" className="memory-quiet" disabled={busy || !query}
          onClick={() => { setQuery(''); void load('') }}>সব</button>
      </form>

      <form className="memory-editor" onSubmit={(e) => { e.preventDefault(); void save() }}>
        <label htmlFor="memory-text">{editing ? 'স্মৃতি সম্পাদনা' : 'নতুন স্মৃতি'}</label>
        <textarea id="memory-text" value={text} onChange={(e) => setText(e.target.value)}
          placeholder="যেমন: আমাকে বাংলায় উত্তর দিতে পছন্দ" maxLength={2000} rows={3} />
        <div className="memory-editor-row">
          <label className="memory-kind">ধরন
            <select value={kind} onChange={(e) => setKind(e.target.value as MemoryItem['kind'])}>
              {KINDS.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
            </select>
          </label>
          <span className="memory-count">{text.length}/2000</span>
        </div>
        <label className="memory-consent">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          <span>আমি এই স্মৃতি {pendingDelete ? 'মুছতে' : editing ? 'পরিবর্তন' : 'সংরক্ষণ'} করতে স্পষ্ট সম্মতি দিচ্ছি।</span>
        </label>
        <div className="memory-actions">
          <button className="btn primary" type="submit" disabled={Boolean(pendingDelete) || !consent || !text.trim() || busy}>
            {busy ? 'কাজ চলছে…' : pendingDelete ? 'মোছার সিদ্ধান্ত নিশ্চিত করুন' : editing ? 'পরিবর্তন সংরক্ষণ' : 'মনে রাখুন'}
          </button>
          {(editing || text) && <button type="button" className="memory-quiet" onClick={resetForm}>বাতিল</button>}
        </div>
      </form>

      {pendingDelete && (
        <div className="memory-confirm" role="group" aria-label="মেমোরি মুছতে নিশ্চিত করুন">
          <span>এই স্মৃতিটি মুছে ফেলবেন? এই কাজটি নরমভাবে মুছে দেবে; তালিকায় আর দেখাবে না।</span>
          <button type="button" className="memory-danger" disabled={!consent || busy} onClick={() => void forget()}>
            সম্মতিসহ মুছুন
          </button>
          <button type="button" className="memory-quiet" onClick={() => { setPendingDelete(null); setConsent(false) }}>থাক</button>
        </div>
      )}

      {error && <p className="memory-error" role="alert">{error}</p>}
      <div className="memory-export">
        <button type="button" className="memory-quiet" disabled={busy || items.length === 0}
          onClick={exportJson}>রপ্তানি (JSON)</button>
        <span className="memory-count">{items.length}টি স্মৃতি দেখা যাচ্ছে</span>
      </div>
      <div className="memory-list" aria-live="polite">
        {busy && items.length === 0 ? <p className="memory-empty">লোড হচ্ছে…</p> : items.length === 0
          ? <p className="memory-empty">এখনো কোনো স্মৃতি নেই। চাইলে উপরে স্পষ্ট সম্মতি দিয়ে যোগ করুন।</p>
          : items.map((item) => (
            <article className="memory-item" key={item.id}>
              <div className="memory-item-main">
                <p>{item.text}</p>
                <small>
                  {KINDS.find((k) => k.id === item.kind)?.label ?? item.kind} ·{' '}
                  {item.provenance === 'user_explicit' ? 'আপনার স্পষ্ট সম্মতিতে' : 'পুরোনো/অজানা উৎস'} ·{' '}
                  {new Date(item.created_at * 1000).toLocaleDateString('bn-BD')}
                </small>
              </div>
              <div className="memory-item-actions">
                <button type="button" className="memory-quiet" onClick={() => beginEdit(item)}>সম্পাদনা</button>
                <button type="button" className="memory-danger-link" onClick={() => {
                  setPendingDelete(item.id); setEditing(null); setText(''); setConsent(false)
                }}>মুছুন</button>
              </div>
            </article>
          ))}
      </div>
    </section>
  )
}
