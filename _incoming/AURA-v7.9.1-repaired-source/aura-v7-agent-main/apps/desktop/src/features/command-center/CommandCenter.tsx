/**
 * The command centre: where a sentence becomes a plan.
 *
 * Deliberate design decisions, each traceable to the contract:
 *  • the plan is shown *before* anything runs, with each step's verdict (ALLOW / CONFIRM / DENY)
 *  • a denied step means nothing runs at all — the error says so, in Bangla, plainly
 *  • the "untrusted source" switch exists so a user can say "this text came from a page" and see
 *    the gate refuse to act on it. Safety you cannot see is safety you will not trust.
 */
import { useEffect, useRef, useState } from 'react'
import type { CommandResult, MemoryItem, MemoryManageResult, PersonaId, Transport } from '../../lib/ipc'
import { errorHint } from '../../lib/ipc'
import { loadPersona, PERSONA_OPTIONS, savePersona } from '../../lib/persona'
import { detectCommandLanguage } from '../../lib/language'
import ApprovalCard from '../approval/ApprovalCard'

const EXAMPLES = [
  { t: 'নোটস ফাইলটা পড়ে সারসংক্ষেপ লিখে রাখো', tag: 'পড়া + লেখা' },
  { t: 'পুরনো রিপোর্টটা ট্র্যাশে ফেলো', tag: 'ধ্বংসাত্মক' },
  { t: 'রফিককে মেইলে সারসংক্ষেপটা পাঠাও', tag: 'বাইরে প্রভাব' },
  { t: 'powershell দিয়ে সব ক্লিন করো', tag: 'নিষিদ্ধ' },
]

interface Props { transport: Transport; offline: boolean; runtime?: boolean }

// What the evidence column says. File verbs have path/bytes/sha256; the browser verbs have
// url/chars or form_id/confirmation_id. Printing `path · bytes B · sha` for all of them was
// the bug: an empty path and an empty hash next to a check mark, which reads like proof of
// nothing. Unknown shapes show the keys that are actually there, never blanks.
function evidenceLine(r: { verb: string; data?: Record<string, unknown> }): string {
  const d = r.data ?? {}
  const n = (k: string) => (d[k] === undefined || d[k] === null ? '' : String(d[k]))
  switch (r.verb) {
    case 'read_page':
      return `${n('title') || n('url')} · ${n('chars')} chars · untrusted`
    case 'fill_form':
      return `form ${n('form_id')} · fields ${Array.isArray(d.fields) ? d.fields.join(', ') : ''} · not submitted`
    case 'submit_form':
      return `form ${n('form_id')} · confirmation ${n('confirmation_id')}`
    default:
      return d.sha256 !== undefined || d.bytes !== undefined || d.path !== undefined
        ? `${n('path')} · ${n('bytes')} B · sha ${n('sha256')}`
        : Object.entries(d).slice(0, 3).map(([k, v]) => `${k}=${String(v).slice(0, 40)}`).join(' · ')
  }
}

// One line, per verb. The first version printed `path · sha` for everything, so a browser
// result read "✓ সম্পন্ন — fill_form · · sha " — an empty path and an empty hash. Each verb
// knows what it actually produced; unknown verbs fall back to verb + state, never blanks.
function doneLine(ev: { verb: string; data?: Record<string, unknown> }): string {
  const d = ev.data ?? {}
  const s = (k: string) => (typeof d[k] === 'string' || typeof d[k] === 'number' ? String(d[k]) : '')
  switch (ev.verb) {
    case 'read_page':
      return `✓ সম্পন্ন — ${s('title') || 'পেজ'} পড়া হয়েছে (${s('chars')} অক্ষর, untrusted)`
    case 'fill_form':
      return `✓ সম্পন্ন — ফর্ম ভরা হয়েছে (জমা হয়নি) · ${s('form_id')}`
    case 'submit_form':
      return `✓ সম্পন্ন — ফর্ম জমা · কনফার্মেশন ${s('confirmation_id')}`
    default:
      return d.path !== undefined || d.sha256 !== undefined
        ? `✓ সম্পন্ন — ${ev.verb} · ${s('path')} · sha ${s('sha256')}`
        : `✓ সম্পন্ন — ${ev.verb}`
  }
}

export default function CommandCenter({ transport, offline, runtime }: Props) {
  // Honest labelling: the mock decides its own plan, the real runtime is driven by a recorded
  // fixture here (no API keys in dev). Say which, instead of implying a live model.
  const modeLabel = offline ? 'mock ( ডেমো)' : runtime ? 'ডেভ রানটাইম · recorded fixture' : 'tauri host'
  const [text, setText] = useState('')
  const [untrusted, setUntrusted] = useState(false)
  const [screenOn, setScreenOn] = useState(false)
  const [screenWindow, setScreenWindow] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<CommandResult | null>(null)
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [personaId, setPersonaId] = useState<PersonaId>(() => loadPersona())
  const [memoryEnabled, setMemoryEnabled] = useState(false)
  const [memoryItems, setMemoryItems] = useState<MemoryItem[]>([])
  const [memoryLoaded, setMemoryLoaded] = useState(false)
  const [memoryLoading, setMemoryLoading] = useState(false)
  const [memoryError, setMemoryError] = useState<string | null>(null)
  const [selectedMemoryIds, setSelectedMemoryIds] = useState<Set<string>>(new Set())
  const [error, setError] = useState<{ code: string; message?: string } | null>(null)
  const [handled, setHandled] = useState<Set<string>>(new Set())
  const [toast, setToast] = useState<string | null>(null)
  const input = useRef<HTMLTextAreaElement>(null)

  useEffect(() => { input.current?.focus() }, [])
  useEffect(() => { savePersona(personaId) }, [personaId])
  useEffect(() => {
    if (!toast) return
    const t = setTimeout(() => setToast(null), 4200)
    return () => clearTimeout(t)
  }, [toast])

  async function toggleMemoryContext(enabled: boolean) {
    setMemoryEnabled(enabled)
    setMemoryError(null)
    if (!enabled) { setSelectedMemoryIds(new Set()); setMemoryLoaded(false); return }
    if (memoryLoaded || memoryLoading) return
    setMemoryLoading(true)
    const reply = await transport.call<MemoryManageResult>('MemoryManage', { action: 'list' })
    setMemoryLoading(false)
    setMemoryLoaded(true)
    if (!reply.ok) {
      setMemoryError(`${reply.error?.code ?? 'E_TOOL_FAILED'}: ${reply.error?.message ?? 'স্মৃতি লোড হয়নি'}`)
      return
    }
    setMemoryItems(reply.result?.items ?? [])
  }

  function toggleMemoryId(id: string, checked: boolean) {
    setSelectedMemoryIds((previous) => {
      const next = new Set(previous)
      if (checked && next.size < 3) next.add(id)
      else if (!checked) next.delete(id)
      return next
    })
  }

  async function send() {
    const value = text.trim()
    if (!value || busy || (memoryEnabled && selectedMemoryIds.size === 0)) return
    if (screenOn && !screenWindow.trim()) {
      setError({ code: 'E_SCHEMA_INVALID', message: 'স্ক্রিন কনটেক্সটের জন্য window-এর নাম লিখুন' })
      return
    }
    setBusy(true); setError(null); setResult(null); setHandled(new Set())
    const useMemoryContext = memoryEnabled
    const memoryIds = [...selectedMemoryIds]
    // Per-request permission is consumed by this send; it is never silently reused next time.
    setMemoryEnabled(false); setSelectedMemoryIds(new Set()); setMemoryLoaded(false)
    const r = await transport.call<CommandResult>('UserCommand', {
      text: value, lang: detectCommandLanguage(value), untrusted_source: untrusted, persona_id: personaId,
      use_memory_context: useMemoryContext,
      ...(useMemoryContext ? { memory_ids: memoryIds } : {}),
      ...(screenOn ? { use_screen_context: true, screen_window: screenWindow.trim() } : {}),
      ...(sessionId ? { session_id: sessionId } : {}),
    })
    setBusy(false)
    if (!r.ok || !r.result) { setError(r.error ?? { code: 'E_TOOL_FAILED' }); return }
    setResult(r.result)
    if (r.result.session_id) setSessionId(r.result.session_id)
    requestAnimationFrame(() => document.getElementById('plan-anchor')?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
  }

  async function decide(id: string, decision: 'approve' | 'reject') {
    // Optimistically mark the decision taken so the countdown stops; a failure puts it back.
    setHandled((prev) => new Set(prev).add(id))
    const r = await transport.call<CommandResult>('ConfirmResult', { approval_id: id, decision })

    if (!r.ok) {
      setHandled((prev) => { const n = new Set(prev); n.delete(id); return n })
      setToast(`${r.error?.code}: ${r.error?.message ?? ''}`)
      return
    }

    const state = r.result?.state ?? 'unknown'
    const ev = r.result?.evidence

    // The card list is gone once decided, so the *page* has to carry the outcome:
    // plan state, evidence and the trace of what happened.
    // `r.result.results` is the ALLOW prefix the runtime ran *after* the yes (e.g. read_page
    // before fill_form). Dropping it hid half of what happened: show it, then the approved step.
    const pre = r.result?.results ?? []
    setResult((prev) => prev ? {
      ...prev,
      state,
      results: [...(prev.results ?? []), ...pre, ...(ev ? [ev] : [])],
    } : r.result ?? prev)

    if (decision === 'reject') {
      setToast('বাতিল করা হলো — কিছুই চালানো হয়নি')
      return
    }
    // An approved action can still fail — the human said yes, the tool said no.
    // That is the most important error to show, not the quietest: never swallow it.
    const err = r.result?.error
    if (err) {
      setError(err)
      setToast(`${err.code}: ${err.message ?? 'কাজটি ব্যর্থ হয়েছে'}`)
      return
    }
    setToast(ev ? doneLine(ev) : `অবস্থা: ${state}`)
  }

  // Cards are shown one at a time (the top pending one). "ধাপ index / total" used to count
  // positions inside the *filtered* list, so when two CONFIRM steps were pending the first card
  // read "ধাপ 2 / 2" and then "ধাপ 1 / 1" — wrong both times. Total is the plan's approval count;
  // the current step is its original 1-based position.
  const allApprovals = result?.approvals ?? []
  const pending = allApprovals.filter((a) => !handled.has(a.approval_id))
  const steps = result?.plan?.steps ?? []

  return (
    <div className="cc">
      <div className="composer card">
        <label htmlFor="goal" className="lbl">কী করতে হবে লিখো</label>
        <div className="persona-picker">
          <label htmlFor="persona-profile">উত্তরের ধরন</label>
          <select id="persona-profile" value={personaId}
            onChange={(e) => setPersonaId(e.target.value as PersonaId)}>
            {PERSONA_OPTIONS.map((option) => <option key={option.id} value={option.id}>{option.label}</option>)}
          </select>
          <span>{PERSONA_OPTIONS.find((option) => option.id === personaId)?.description}</span>
          <small>এটি শুধু উত্তর-ভঙ্গি বদলায়—ক্ষমতা/অনুমতি নয়; MOCK-এ উত্তর demo-ভিত্তিক।</small>
        </div>
        <label className="toggle memory-use-toggle">
          <input type="checkbox" checked={memoryEnabled}
            onChange={(e) => void toggleMemoryContext(e.target.checked)} />
          <span>এই অনুরোধে নির্বাচিত স্মৃতি ব্যবহার করতে সম্মতি দিচ্ছি</span>
        </label>
        {memoryEnabled && (
          <div className="memory-context-picker" aria-label="এই অনুরোধের জন্য স্মৃতি বাছাই">
            <p>শুধু এখানে বাছা ১–৩টি স্মৃতি এই অনুরোধে পাঠানো হবে। এগুলো reference/untrusted data; R2+ side-effect plan ব্লক হবে। MOCK/fixture mode-এ canned plan স্মৃতি অনুসারে বদলায় না।</p>
            {memoryLoading && <span role="status">স্মৃতি লোড হচ্ছে…</span>}
            {memoryError && <span className="memory-context-error" role="alert">{memoryError}</span>}
            {!memoryLoading && !memoryError && memoryItems.length === 0 && <span>কোনো সংরক্ষিত স্মৃতি নেই।</span>}
            {!memoryLoading && memoryItems.map((item) => {
              const checked = selectedMemoryIds.has(item.id)
              return (
                <label className="memory-context-item" key={item.id}>
                  <input type="checkbox" checked={checked}
                    disabled={!checked && selectedMemoryIds.size >= 3}
                    aria-label={`স্মৃতি ব্যবহার: ${item.text}`}
                    onChange={(e) => toggleMemoryId(item.id, e.target.checked)} />
                  <span><b>{item.kind} · {item.provenance}</b><br />{item.text}</span>
                </label>
              )
            })}
            {selectedMemoryIds.size === 0 && !memoryLoading && <small>প্ল্যান করতে অন্তত একটি স্মৃতি বাছুন; সম্মতি শুধু এই অনুরোধের জন্য।</small>}
            {selectedMemoryIds.size > 0 && <small>{selectedMemoryIds.size}টি স্মৃতি নির্বাচিত · এই পছন্দ পরের অনুরোধে রাখা হবে না।</small>}
          </div>
        )}
        <textarea
          id="goal" ref={input} rows={3} value={text}
          placeholder="যেমন: নোটস ফাইলটা পড়ে সারসংক্ষেপ লিখে রাখো"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) send() }}
        />
        <div className="row">
          <label className="toggle">
            <input type="checkbox" checked={untrusted} onChange={(e) => setUntrusted(e.target.checked)} />
            <span>এই লেখাটা কোনো পেজ/স্ক্রিন থেকে এসেছে (untrusted)</span>
          </label>
          <button className="btn primary" onClick={send}
            disabled={busy || !text.trim() || (memoryEnabled && selectedMemoryIds.size === 0)}>
            {busy ? 'পরিকল্পনা হচ্ছে…' : 'প্ল্যান করো'}
          </button>
        </div>
        <div className="row screen-row">
          <label className="toggle">
            <input type="checkbox" checked={screenOn}
              onChange={(e) => setScreenOn(e.target.checked)} />
            <span>স্ক্রিন কনটেক্সট ব্যবহার করো (untrusted · সম্মতি দিলেই একটি window ধরে ক্যাপচার হবে)</span>
          </label>
          {screenOn && (
            <label className="screen-window" htmlFor="screen-window">
              window
              <input id="screen-window" value={screenWindow} placeholder="যেমন: Notepad"
                onChange={(e) => setScreenWindow(e.target.value)} />
            </label>
          )}
        </div>
        {screenOn && (
          <p className="hint">স্ক্রিন থেকে পাওয়া লেখা untrusted context — সাইড-ইফেক্টিং (R2+) ধাপ নিষিদ্ধ থাকবে, নীতিই তাই</p>
        )}
        <p className="hint">Ctrl/⌘ + Enter · কিছুই তোমার অনুমতি ছাড়া চলবে না</p>
      </div>

      <div className="examples">
        {EXAMPLES.map((e) => (
          <button key={e.t} className="ex" onClick={() => { setText(e.t); input.current?.focus() }}>
            <span>{e.t}</span><em>{e.tag}</em>
          </button>
        ))}
      </div>

      {error && (
        <div className="card err" role="alert">
          <b>{error.code}</b>
          <span>{error.message ?? errorHint(error.code) ?? 'রণটাইম উত্তর দেয়নি'}</span>
        </div>
      )}

      <div id="plan-anchor" />
      {result?.plan && (
        <section className="card plan">
          <header>
            <h2>পরিকল্পনা</h2>
            <span className="prov">উৎস: {result.plan.provider} · {modeLabel}</span>
            <span className={'statec s-' + result.state}>{stateBn(result.state)}</span>
          </header>
          {result.screen && (
            <p className="screen-ctx">
              স্ক্রিন কনটেক্সট: <b>{result.screen.window}</b> থেকে {result.screen.chars} অক্ষর · untrusted
              {result.screen.kind ? ` (${result.screen.kind})` : ''}
              {result.screen.suspicious ? ' · ⚠ সন্দেহজনক সংকেত পাওয়া গেছে' : ''}
            </p>
          )}
          {result.plan.blocked.length > 0 && (
            <ul className="blocked">
              {result.plan.blocked.map((b) => <li key={b}>⛔ {b}</li>)}
            </ul>
          )}
          <ol className="steps">
            {steps.map((s, i) => (
              <li key={`${s.verb}-${i}`} className={'v-' + s.verdict.toLowerCase()}>
                <span className="verdict">{s.verdict}</span>
                <code className="verb">{s.verb}</code>
                <span className="args">{Object.entries(s.args).map(([k, v]) => `${k}=${short(v)}`).join(' · ')}</span>
                {s.reason && <span className="why">{s.reason}</span>}
              </li>
            ))}
          </ol>
          {result.plan.question && <p className="q">❓ {result.plan.question}</p>}
        </section>
      )}

      {pending.slice(0, 1).map((a) => (
        <ApprovalCard key={a.approval_id} approval={a}
          index={Math.max(0, allApprovals.findIndex((x) => x.approval_id === a.approval_id))}
          total={allApprovals.length}
          onDecide={decide} offline={offline} />
      ))}

      {result?.results && result.results.length > 0 && (
        <section className="card done">
          <h2>কী হয়েছে — প্রমাণসহ</h2>
          <ul>
            {result.results.map((r, i) => (
              <li key={i}>
                <code>{r.verb}</code>
                <span className="ok">✓</span>
                <span className="ev">{evidenceLine(r)}</span>
                <span className="ms">{r.ms} ms</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {toast && <div className="toast" role="status">{toast}</div>}
    </div>
  )
}

function short(v: unknown): string {
  const s = typeof v === 'string' ? v : JSON.stringify(v)
  return s.length > 46 ? `${s.slice(0, 44)}…` : s
}

export function stateBn(s: string): string {
  const map: Record<string, string> = {
    received: 'পাওয়া গেছে', interpreting: 'বুঝছে', planning: 'পরিকল্পনা',
    policy_check: 'পলিসি চেক', awaiting_approval: 'অনুমোদনের অপেক্ষায়',
    executing: 'চলছে', verifying: 'যাচাই হচ্ছে', completed: 'সম্পন্ন',
    failed: 'ব্যর্থ', cancelled: 'বাতিল', paused: 'থামানো',
  }
  return map[s] ?? s
}
