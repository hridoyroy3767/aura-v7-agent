/**
 * The right-rail chat box: type a sentence, get back what the runtime actually decided.
 *
 * Honesty rules (same as the Command Center): every AURA reply is composed from the real
 * UserCommand response — plan verdicts, blocked steps, approval asks, completion evidence,
 * or the error code. This panel never invents an answer of its own, and in mock mode the
 * empty state says MOCK so a demo cannot be mistaken for a live model. Approvals are not
 * decided here: the reply points at the Command Center, where the approval card lives.
 */
import { useEffect, useRef, useState } from 'react'
import { convertFileSrc, isTauri } from '@tauri-apps/api/core'
import {
  errorHint,
  type CommandResult,
  type MemoryItem,
  type MemoryManageResult,
  type Transport,
} from '../../lib/ipc'
import { stateBn } from '../command-center/CommandCenter'
import { detectCommandLanguage } from '../../lib/language'
export { detectCommandLanguage } from '../../lib/language'
import { isHomeView, type HomeView } from '../../lib/views'
import './home-chat.css'

interface ChatMessage {
  id: number
  role: 'user' | 'aura'
  text: string
  error?: boolean
  action?: { label: string; view: HomeView }
  /** v7.6: a saved screenshot/recording path shown inline (Tauri asset protocol). */
  image?: string
}

/** Bengali digits for the Bengali UI — 2 becomes ২. */
function bn(n: number): string {
  return String(n).replace(/[0-9]/g, (d) => '০১২৩৪৫৬৭৮৯'.charAt(Number(d)))
}

/** v7.6: true when the typed request is asking for a screen recording — used only
 *  to show the visible "recording in progress" note, never for a security decision. */
export function isRecordingRequest(text: string): boolean {
  return /রেকর্ড|record/i.test(text) && /স্ক্রিন|screen/i.test(text)
}

/** Local file → renderable URL inside the Tauri WebView; null in dev browsers,
 *  where the path line already tells the user where the file is. */
export function screenshotSrc(path: string): string | null {
  return isTauri() ? convertFileSrc(path) : null
}

/**
 * v7.8: ask the desktop host to drop the recording stop-marker. This runs in the
 * Tauri process, so it works even while the Python runtime is busy recording —
 * the recorder polls the marker between frames and stops early, honestly.
 */
export async function requestRecordingStop(): Promise<boolean> {
  const tauri = (globalThis as unknown as {
    __TAURI__?: { core?: { invoke?: (...a: unknown[]) => unknown }, invoke?: (...a: unknown[]) => unknown }
  }).__TAURI__
  const fn = tauri?.core?.invoke ?? tauri?.invoke
  if (!fn) return false
  try {
    await fn('mark_recording_stop')
    return true
  } catch {
    return false          // the recorder still honours its own time cap
  }
}

/**
 * One reply, built only from what the runtime returned. A plan is summarised with its
 * verdict counts; a pending approval says plainly that nothing has run yet and sends the
 * human to the approval card; a plan-level error (e.g. E_POLICY_DENY) is shown as-is.
 */
export function composeReply(result: CommandResult): { text: string; action?: ChatMessage['action']; image?: string } {
  const lines: string[] = []
  let image: string | undefined
  const plan = result.plan
  // A plan that only speaks (chatter/clarify) is conversation — never dress it up
  // with state dumps or "done" stamps.
  const conversational = Boolean(plan?.question) && (plan?.steps?.length ?? 0) === 0 && !result.error

  if (result.error) {
    const hint = errorHint(result.error.code)
    lines.push(`${result.error.code} — ${result.error.message ?? hint ?? 'কিছুই চালানো হয়নি'}`)
    if (hint && result.error.message) lines.push(`💡 ${hint}`)
    // proactive: AURA offers the next step instead of leaving a dead end
    lines.push('🔧 সমস্যাটা নিজে ধরতে চাইলে "ডায়াগনস্টিক চালাও" বলো — AURA যাচাই করে বলবে কী ভুল হচ্ছে।')
  }

  const autoMemory: string[] = (result as { memory?: { auto?: string[] } }).memory?.auto ?? []
  if (autoMemory.length > 0) {
    lines.push(`🧠 মনে আছে: ${autoMemory.join(' · ')}`)
  }
  if (plan && plan.steps.length > 0) {
    const counts = { ALLOW: 0, CONFIRM: 0, DENY: 0 }
    for (const step of plan.steps) counts[step.verdict] += 1
    lines.push(
      `${bn(plan.steps.length)} ধাপের পরিকল্পনা · ALLOW ${bn(counts.ALLOW)} · CONFIRM ${bn(counts.CONFIRM)} · DENY ${bn(counts.DENY)}`,
    )
    for (const blocked of plan.blocked) lines.push(`⛔ ${blocked}`)
    if (plan.question) lines.push(`❓ ${plan.question}`)
  } else if (plan?.question) {
    // v7.9: local chatter answers (greetings, thanks) speak as plain replies —
    // a ❓ mark is for real clarifying questions, not conversation.
    lines.push(plan.question)
  } else if (!result.error) {
    lines.push(`অবস্থা: ${stateBn(result.state)}`)
  }

  const pending = (result.approvals ?? []).length
  if (pending > 0) {
    lines.push(`${bn(pending)}টি ধাপে তোমার অনুমোদন লাগবে — কিছুই এখনো চলেনি।`)
    return { text: lines.join('\n'), action: { label: 'কমান্ড সেন্টারে সিদ্ধান্ত নাও', view: 'assistant' } }
  }

  if (result.results && result.results.length > 0) {
    lines.push(`✓ সম্পন্ন — ${result.results.map((r) => r.verb).join(', ')}`)
    // v7.1 research layer: the citation-locked answer, then the raw rows' links —
    // the links stay visible even when no model was available to summarise.
    if (result.research?.answer) lines.push(result.research.answer)
    for (const r of result.results) {
      // v7.3: verbs whose evidence *is* the answer say it in words — a file path or a
      // temperature hidden in raw evidence helps nobody.
      const data = r.data as Record<string, unknown>
      if (r.verb === 'get_weather' && typeof data.temp_c === 'number') {
        lines.push(
          `আবহাওয়া (${String(data.location ?? '')}${data.country ? `, ${String(data.country)}` : ''}): `
          + `${bn(data.temp_c)}°C, ${String(data.desc ?? '')} — অনুভব ${bn(Number(data.feels_like_c ?? 0))}°, `
          + `আর্দ্রতা ${bn(Number(data.humidity ?? 0))}%`,
        )
      } else if (r.verb === 'remember_memory' && typeof data.text === 'string') {
        lines.push(`✓ মনে রাখলাম: ${data.text}`)
      } else if (r.verb === 'forget_memory' && data.forgotten) {
        lines.push(`✓ ভুলে গেছি: ${String(data.text ?? '')}`)
      } else if (r.verb === 'recall_memory' && Array.isArray(data.rows)) {
        const rows = data.rows as Array<{ text?: string; kind?: string }>
        if (rows.length === 0) {
          lines.push(`🧠 "${String(data.query ?? '')}" নিয়ে কিছু সংরক্ষিত পাইনি — চাইলে মনে রাখতে বলো।`)
        } else {
          lines.push(`🧠 মনে পাওয়া ${bn(rows.length)}টি: ${rows.map((m) => m.text ?? '').join(' · ')}`)
        }
      } else if (r.verb === 'system_doctor' && data.checks) {
        const checks = data.checks as Array<{ name?: string; ok?: boolean; detail?: string }>
        const bad = checks.filter((c) => !c.ok)
        lines.push(`🩺 ডায়াগনস্টিক: ${String(data.summary ?? '')}`)
        for (const c of bad) lines.push(`✗ ${c.name}: ${String(c.detail ?? '')}`)
      } else if ((r.verb === 'take_screenshot' || r.verb === 'record_screen') && typeof data.path === 'string') {
        if (r.verb === 'take_screenshot') {
          lines.push(`স্ক্রিনশট সেভ হয়েছে: ${data.path}`)
          image = data.path
          // v9 (STONIC port): the scan carries the screen's text — instant, no AI key
          if (typeof data.text === 'string' && data.text.trim()) {
            lines.push('📝 স্ক্রিনের লেখা:')
            lines.push(data.text.slice(0, 600) + (data.text.length > 600 ? '…' : ''))
          }
        } else {
          const video = data.mime === 'video/mp4' ? 'ভিডিও' : 'রেকর্ডিং'
          lines.push(
            `${data.stopped_early ? '⏹️ থামানো হয়েছে' : `${video} সেভ হয়েছে`}: ${data.path}`
            + (typeof data.frames === 'number' ? ` (${bn(data.frames)} ফ্রেম, ${bn(Number(data.seconds ?? 0))} সে.)` : '')
            + (typeof data.note === 'string' && data.note ? ` — ${data.note}` : ''),
          )
        }
      } else if (r.verb === 'explain_screenshot' && typeof data.description === 'string') {
        lines.push(`🖥️ স্ক্রিনে যা দেখছি: ${data.description}`)
        if (typeof data.path === 'string') image = data.path
      } else if (r.verb === 'read_page' && typeof data.text === 'string') {
        lines.push(`📄 পাতা/ট্যাবের লেখা (${data.title ? String(data.title) : 'পাতা'}):`)
        lines.push(data.text.slice(0, 600) + (data.text.length > 600 ? '…' : ''))
      } else if (r.verb === 'open_app' && typeof data.exe_id === 'string') {
        lines.push(`খুলেছি: ${String(data.exe_id)}${data.window_title ? ` — ${String(data.window_title)}` : ''}`
          + `${data.profile ? ` (${String(data.profile)} প্রোফাইলে)` : ''}`)
      } else if (r.verb === 'list_browser_tabs') {
        const tabbed = data as { windows?: Array<{ title?: string; tabs?: string[] }>; count?: number }
        if (Array.isArray(tabbed.windows)) {
          lines.push(`🗂 খোলা ট্যাব ${bn(Number(tabbed.count ?? 0))}টি:`)
          for (const w of tabbed.windows) {
            lines.push(`▸ ${String(w.title ?? '')}: ${(w.tabs ?? []).join(' · ')}`)
          }
        }
      } else if (r.verb === 'play_youtube' && typeof data.url === 'string') {
        lines.push(`খুলেছি: ${String(data.title || data.url)}`)
      }
      const rows = (r.data as { results?: Array<{ title?: string; url?: string; published?: string }> }).results
      for (const row of (rows ?? []).slice(0, 5)) {
        if (row.url) lines.push(`• ${row.title ?? ''}${row.published ? ` (${row.published})` : ''} — ${row.url}`)
      }
    }
  } else if (result.state === 'completed' && !conversational) {
    lines.push('✓ সম্পন্ন')
  }

  return { text: lines.join('\n'), ...(image ? { image } : {}) }
}

interface HomeChatProps {
  transport: Transport
  offline: boolean
  onNavigate: (view: HomeView) => void
  onOpenVoice: () => void
}

const MODE_LABEL: Record<Transport['kind'], { text: string; mock: boolean }> = {
  tauri: { text: 'AURA HOST', mock: false },
  runtime: { text: 'DEV RUNTIME', mock: false },
  mock: { text: 'MOCK · ডেমো উত্তর', mock: true },
}

const TABS_KEY = 'aura.chat.conversations.v1'
const MAX_TABS = 12

interface Conversation {
  id: string
  title: string
  messages: ChatMessage[]
  sessionId: string | null
}

const MAX_MESSAGES_PER_TAB = 200

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** Local storage is user-editable and may be stale/corrupt; validate before rendering. */
function sanitizeConversations(value: unknown): Conversation[] {
  if (!Array.isArray(value)) return []
  const safe: Conversation[] = []
  for (const candidate of value.slice(-MAX_TABS)) {
    if (!isRecord(candidate) || typeof candidate.id !== 'string' || !candidate.id.trim()
      || typeof candidate.title !== 'string' || !Array.isArray(candidate.messages)) continue
    const messages: ChatMessage[] = candidate.messages.slice(-MAX_MESSAGES_PER_TAB).flatMap((item, index) => {
      if (!isRecord(item) || (item.role !== 'user' && item.role !== 'aura') || typeof item.text !== 'string') return []
      const message: ChatMessage = {
        id: Number.isSafeInteger(item.id) && Number(item.id) > 0 ? Number(item.id) : index + 1,
        role: item.role,
        text: item.text.slice(0, 12000),
      }
      if (item.error === true) message.error = true
      if (typeof item.image === 'string' && item.image.length <= 2048) message.image = item.image
      if (isRecord(item.action) && typeof item.action.label === 'string'
        && isHomeView(item.action.view)) {
        message.action = { label: item.action.label.slice(0, 100), view: item.action.view }
      }
      return [message]
    })
    safe.push({
      id: candidate.id.slice(0, 80),
      title: candidate.title.slice(0, 100),
      messages,
      sessionId: typeof candidate.sessionId === 'string' && candidate.sessionId.length <= 80 ? candidate.sessionId : null,
    })
  }
  // Duplicate ids make tab selection ambiguous; keep the first occurrence only.
  return safe.filter((conversation, index) => safe.findIndex((item) => item.id === conversation.id) === index)
}

function loadConversations(): Conversation[] {
  try {
    const raw = window.localStorage.getItem(TABS_KEY)
    const parsed: unknown = raw ? JSON.parse(raw) : null
    const safe = sanitizeConversations(parsed)
    if (safe.length) return safe
  } catch {
    // corrupt or unavailable storage — start clean, never crash the chat
  }
  return [{ id: 'c1', title: 'নতুন কথোপকথন', messages: [], sessionId: null }]
}

function saveConversations(items: Conversation[]) {
  try {
    window.localStorage.setItem(TABS_KEY, JSON.stringify(items.slice(-MAX_TABS)))
  } catch {
    // storage full/blocked — the live conversation still works in memory
  }
}

export function HomeChat({ transport, offline, onNavigate, onOpenVoice }: HomeChatProps) {
  // v7.9: ChatGPT/Gemini-style tabs — every tab keeps its own conversation,
  // its own session memory in the engine, and comes back after a restart.
  const [conversations, setConversations] = useState<Conversation[]>(loadConversations)
  const [activeId, setActiveId] = useState<string>(() => conversations[0]?.id ?? 'c1')
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [pendingNote, setPendingNote] = useState<string | null>(null)
  const nextId = useRef(0)
  const scrollRef = useRef<HTMLDivElement>(null)
  const mode = MODE_LABEL[offline ? 'mock' : transport.kind] ?? MODE_LABEL.mock

  const active = conversations.find((c) => c.id === activeId) ?? conversations[0]
  const messages = active?.messages ?? []

  useEffect(() => { saveConversations(conversations) }, [conversations])

  useEffect(() => {
    const el = scrollRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages.length, busy, activeId])

  function newTab() {
    if (conversations.length >= MAX_TABS) return
    const id = `c${Date.now()}`
    setConversations((prev) => [...prev, { id, title: 'নতুন কথোপকথন', messages: [], sessionId: null }])
    setActiveId(id)
  }

  function closeTab(id: string) {
    setConversations((prev) => {
      const rest = prev.filter((c) => c.id !== id)
      if (!rest.length) return prev            // always keep one tab open
      const next = rest[rest.length - 1]
      if (id === activeId && next) setActiveId(next.id)
      return rest
    })
  }

  async function send() {
    const value = draft.trim()
    if (!value || busy || !active) return
    const tabId = active.id
    const tabSession = active.sessionId
    setDraft('')
    setConversations((prev) => prev.map((c) => (c.id === tabId
      ? {
          ...c,
          title: c.messages.length === 0 ? (value.length > 16 ? `${value.slice(0, 16)}…` : value) : c.title,
          messages: [...c.messages, { id: (nextId.current += 1), role: 'user', text: value }],
        }
      : c)))
    setBusy(true)
    // v7.6: a visible recording indicator while a recording request is running —
    // the capture is consent-gated (R2) and bounded; this just says it is happening.
    setPendingNote(isRecordingRequest(value)
      ? '⏺️ স্ক্রিন রেকর্ডিং চলছে — নিজে থেমে যাবে (সর্বোচ্চ ২ মিনিট)…'
      : null)
    try {
      const reply = await transport.call<CommandResult>('UserCommand', {
        text: value,
        lang: detectCommandLanguage(value),
        ...(tabSession ? { session_id: tabSession } : {}),
      })
      if (!reply.ok || !reply.result) {
        const code = reply.error?.code ?? 'E_TOOL_FAILED'
        const detail = reply.error?.message ?? errorHint(code) ?? 'রানটাইম উত্তর দেয়নি'
        setConversations((prev) => prev.map((c) => (c.id === tabId
          ? { ...c, messages: [...c.messages, { id: (nextId.current += 1), role: 'aura', text: `${code} — ${detail}`, error: true }] }
          : c)))
        return
      }
      const sessionId = reply.result.session_id
      const { text, action } = composeReply(reply.result)
      setConversations((prev) => prev.map((c) => (c.id === tabId
        ? {
            ...c,
            sessionId: sessionId ?? c.sessionId,
            messages: [...c.messages, { id: (nextId.current += 1), role: 'aura', text, action }],
          }
        : c)))
    } catch {
      setConversations((prev) => prev.map((c) => (c.id === tabId
        ? {
            ...c,
            messages: [...c.messages, {
              id: (nextId.current += 1),
              role: 'aura',
              text: 'E_RUNTIME_DOWN — রানটাইমের সাথে যোগাযোগ হয়নি',
              error: true,
            }],
          }
        : c)))
    } finally {
      setBusy(false)
      setPendingNote(null)
    }
  }

  return (
    <div className="home-chat">
      <div className="home-chat-tabs" role="tablist" aria-label="কথোপকথন">
        {conversations.map((c) => (
          <span key={c.id} className={`home-chat-tab${c.id === activeId ? ' is-active' : ''}`}>
            <button type="button" role="tab" aria-selected={c.id === activeId}
              className="home-chat-tab-btn" onClick={() => setActiveId(c.id)}>
              {c.title}
            </button>
            {conversations.length > 1 && (
              <button type="button" className="home-chat-tab-close" aria-label={`ট্যাব বন্ধ: ${c.title}`}
                onClick={() => closeTab(c.id)}>×</button>
            )}
          </span>
        ))}
        <button type="button" className="home-chat-tab-new" onClick={newTab}
          aria-label="নতুন কথোপকথন" title="নতুন কথোপকথন"
          disabled={conversations.length >= MAX_TABS}>+</button>
      </div>

      <div className="home-chat-scroll" ref={scrollRef}>
        {messages.length === 0 && !busy && (
          <div className="home-chat-empty">
            <span className="home-chat-empty-icon" aria-hidden>◈</span>
            <b>SYSTEM READY</b>
            <p>AURA তোমার ব্যক্তিগত সহকারী। যা করতে চাও লিখো — কাজ চালানোর আগে পরিকল্পনা আর তোমার অনুমোদন দেখাব।</p>
            <span className={`home-chat-mode ${mode.mock ? 'is-mock' : ''}`}>{mode.text}</span>
          </div>
        )}

        <ul className="home-chat-messages" aria-live="polite">
          {messages.map((message) => {
            const action = message.action
            return (
              <li key={message.id} className={`home-chat-msg ${message.role === 'user' ? 'msg-user' : 'msg-aura'}${message.error ? ' msg-error' : ''}`}>
                {message.text}
                {message.image && screenshotSrc(message.image) && (
                  <img className="home-chat-shot" alt="সেভ করা স্ক্রিনশট"
                    src={screenshotSrc(message.image) ?? undefined} />
                )}
                {action && (
                  <button type="button" className="home-chat-msg-action"
                    onClick={() => onNavigate(action.view)}>
                    {action.label} <span aria-hidden>↗</span>
                  </button>
                )}
              </li>
            )
          })}
        </ul>

        {busy && (
          <div className="home-chat-typing" role="status">
            <i aria-hidden /><i aria-hidden /><i aria-hidden />
            <span>{pendingNote ?? 'AURA পরিকল্পনা করছে…'}</span>
            {pendingNote && isTauri() && (
              <button type="button" className="home-chat-stop"
                onClick={() => { void requestRecordingStop() }}>
                ⏹️ থামাও
              </button>
            )}
          </div>
        )}
      </div>

      <form className="home-chat-compose" onSubmit={(e) => { e.preventDefault(); void send() }}>
        <button type="button" className="home-chat-iconbtn" onClick={onOpenVoice}
          aria-label="লাইভ ভয়েস খোলো" title="লাইভ ভয়েস">◉</button>
        <input value={draft} onChange={(e) => setDraft(e.target.value)}
          placeholder="AURA-কে লিখো…" aria-label="বার্তা লিখো" />
        <button type="submit" className="home-chat-send" aria-label="বার্তা পাঠাও"
          disabled={busy || !draft.trim()}>↑</button>
      </form>
    </div>
  )
}

interface HomeNotesProps {
  transport: Transport
  onNavigate: (view: HomeView) => void
}

/** NOTES tab: the same user-owned memories, read-only, inside the rail. */
export function HomeNotes({ transport, onNavigate }: HomeNotesProps) {
  const [items, setItems] = useState<MemoryItem[] | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    void (async () => {
      const reply = await transport.call<MemoryManageResult>('MemoryManage', { action: 'list' })
      if (!alive) return
      if (!reply.ok || !reply.result) {
        setFailed(true)
        setItems(null)
      } else {
        setFailed(false)
        setItems(reply.result.items ?? [])
      }
    })()
    return () => { alive = false }
  }, [transport])

  return (
    <div className="home-notes">
      <header className="home-notes-head">
        <b>NOTES · সংরক্ষিত নোট</b>
        <span>শুধু তুমি যা সংরক্ষণ করেছ — নিজে থেকে কিছু তৈরি হয় না।</span>
      </header>
      <ul className="home-notes-list" aria-live="polite">
        {failed && <li className="home-notes-empty home-notes-error" role="alert">নোটের তালিকা আনা যায়নি। আবার চেষ্টা করো।</li>}
        {!failed && items === null && <li className="home-notes-empty" role="status">নোট লোড হচ্ছে…</li>}
        {!failed && items?.length === 0 && (
          <li className="home-notes-empty">
            <b>এখনো কোনো নোট নেই</b>
            <span>মেমোরি ভিউ থেকে তোমার তথ্য যোগ করো।</span>
          </li>
        )}
        {items?.map((item) => (
          <li key={item.id} className="home-note-item">
            <b>{item.kind} · {item.provenance === 'user_explicit' ? 'তুমি যোগ করেছ' : 'সংরক্ষিত'}</b>
            <span>{item.text}</span>
          </li>
        ))}
      </ul>
      <div className="home-notes-footer">
        <button type="button" onClick={() => onNavigate('memory')}>মেমোরি ভিউ খোলো <span aria-hidden>↗</span></button>
      </div>
    </div>
  )
}
