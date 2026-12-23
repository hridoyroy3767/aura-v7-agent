import { invoke, isTauri } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { useLiveVoice, type LiveEvent } from './use-live-voice'
import ApprovalCard from '../approval/ApprovalCard'
import { stateBn } from '../command-center/CommandCenter'
import { loadPersona } from '../../lib/persona'
import type { CommandResult, Transport } from '../../lib/ipc'
import { errorHint } from '../../lib/ipc'
import { detectCommandLanguage } from '../../lib/language'
import './voice.css'

type Line = { role: 'user' | 'assistant'; text: string }
type NativeVoiceToken = { token: string; model: string; setup: Record<string, unknown>; websocketUrl: string }
export type VoicePresence = 'idle' | 'connecting' | 'active' | 'muted'

const statusText: Record<string, string> = {
  idle: 'কথা শুরু করতে প্রস্তুত',
  connecting: 'ভয়েস সংযোগ তৈরি হচ্ছে…',
  connected: 'AURA শুনছে — কথা বলুন',
  stopping: 'কল শেষ হচ্ছে…',
  closed: 'কল শেষ হয়েছে',
}

export default function VoicePanel({
  transport,
  onPresenceChange,
  pttShortcut = null,
}: {
  transport: Transport
  onPresenceChange?: (presence: VoicePresence) => void
  pttShortcut?: string | null
}) {
  const [lines, setLines] = useState<Line[]>([])
  const [editingIndex, setEditingIndex] = useState<number | null>(null)
  const [editDraft, setEditDraft] = useState('')
  // Voice → command bridge: a user transcript line becomes a command only on an
  // explicit send, through the same UserCommand IPC as the Command Center.
  const [sendingIndex, setSendingIndex] = useState<number | null>(null)
  // Typed command box (v7.2): the screen the user talks to must also accept typing.
  const [composeDraft, setComposeDraft] = useState('')
  const [composeBusy, setComposeBusy] = useState(false)
  const [commandResult, setCommandResult] = useState<CommandResult | null>(null)
  const [handled, setHandled] = useState<Set<string>>(new Set())
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [personaId] = useState(() => loadPersona())
  const [consented, setConsented] = useState(false)
  const [relayReady, setRelayReady] = useState<boolean | null>(null)
  const [apiKeyDraft, setApiKeyDraft] = useState('')
  const [keySaving, setKeySaving] = useState(false)
  const [nativeError, setNativeError] = useState<string | null>(null)
  const [launching, setLaunching] = useState(false)
  const [pttPressed, setPttPressed] = useState(false)
  const endRef = useRef<HTMLDivElement>(null)
  const devRelay = import.meta.env.DEV
  const inTauri = isTauri()

  const onEvent = useCallback((event: LiveEvent) => {
    const content = event.serverContent
    const entries: Array<[Line['role'], string | undefined]> = [
      ['user', content?.inputTranscription?.text],
      ['assistant', content?.outputTranscription?.text],
    ]
    for (const [role, text] of entries) {
      if (!text?.trim()) continue
      setLines((previous) => {
        const last = previous[previous.length - 1]
        if (last?.role === role) return [...previous.slice(0, -1), { role, text: last.text + text }]
        return [...previous, { role, text }]
      })
    }
    if (event.type === 'app.tool') {
      // v7.5: voice-to-PC — show the action line so the user sees what really ran.
      const verb = String(event.verb ?? '')
      const ok = Boolean(event.ok)
      const detail = String(event.detail ?? '')
      setLines((previous) => [...previous, { role: 'assistant', text: ok ? `🔧 ${verb} — হয়ে গেছে` : `🔧 ${verb} — হয়নি (${detail})` }])
    }
    if (event.type === 'app.closed') setConsented(false)
  }, [])
  // v7.5: the packaged voice-to-PC bridge. Every model tool call lands in the
  // runtime's ToolInvoke (untrusted path — R0/R1 only, R2+ refused with a reason
  // the model speaks aloud). A thrown E_ code becomes an honest spoken failure.
  const invokeTool = useCallback(async (verb: string, args: Record<string, unknown>) => {
    try {
      return await invoke<unknown>('ipc_call', { op: 'ToolInvoke', payload: { verb, args } })
    } catch (e) {
      const s = e instanceof Error ? e.message : String(e ?? '')
      throw new Error(/\bE_[A-Z_]+/.exec(s)?.[0] ?? (s || 'E_TOOL_FAILED'))
    }
  }, [])
  const voice = useLiveVoice({ onEvent, invokeTool })
  const canStart = voice.status === 'idle' || voice.status === 'closed'
  const voicePresence: VoicePresence = voice.status === 'connecting'
    ? 'connecting'
    : voice.status === 'connected' ? (voice.muted ? 'muted' : 'active') : 'idle'
  const pttEnabled = Boolean(pttShortcut)

  useEffect(() => { onPresenceChange?.(voicePresence) }, [onPresenceChange, voicePresence])
  useEffect(() => () => onPresenceChange?.('idle'), [onPresenceChange])
  useEffect(() => {
    if (!inTauri || !pttEnabled) {
      setPttPressed(false)
      return
    }
    let cancelled = false
    let unlisten: (() => void) | undefined
    void listen<boolean>('aura-ptt', (event) => setPttPressed(event.payload))
      .then((stopListening) => {
        if (cancelled) stopListening()
        else unlisten = stopListening
      })
      .catch(() => {})
    return () => {
      cancelled = true
      unlisten?.()
    }
  }, [inTauri, pttEnabled])

  const previousPttEnabled = useRef(pttEnabled)
  useEffect(() => {
    const changed = previousPttEnabled.current !== pttEnabled
    previousPttEnabled.current = pttEnabled
    if (changed && voice.status === 'connected') voice.setMuted(true)
  }, [pttEnabled, voice.status, voice.setMuted])
  useEffect(() => {
    if (pttEnabled && voice.status === 'connected') voice.setMuted(!pttPressed)
  }, [pttEnabled, pttPressed, voice.status, voice.setMuted])

  const canUseVoice = devRelay ? relayReady === true : inTauri && relayReady === true

  useEffect(() => {
    if (devRelay) {
      const controller = new AbortController()
      void fetch('/api/live/status', { cache: 'no-store', signal: controller.signal })
        .then((response) => response.ok ? response.json() as Promise<{ configured?: boolean }> : { configured: false })
        .then((status) => setRelayReady(status.configured === true))
        .catch(() => { if (!controller.signal.aborted) setRelayReady(false) })
      return () => controller.abort()
    }
    if (!inTauri) {
      setRelayReady(false)
      return
    }
    let active = true
    void invoke<boolean>('voice_key_status')
      .then((configured) => { if (active) setRelayReady(configured) })
      .catch(() => { if (active) { setRelayReady(false); setNativeError('OS credential store পাওয়া যায়নি।') } })
    return () => { active = false }
  }, [devRelay, inTauri])

  useEffect(() => {
    const end = endRef.current
    if (typeof end?.scrollIntoView === 'function') end.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [lines])

  async function saveKey(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!inTauri || apiKeyDraft.trim().length < 20 || keySaving) return
    setKeySaving(true)
    setNativeError(null)
    try {
      await invoke('save_gemini_api_key', { apiKey: apiKeyDraft })
      setApiKeyDraft('')
      setRelayReady(true)
      // same keyring entry feeds the text planner's sidecar env — restart so both live
      try { await invoke('sidecar_restart') } catch { /* the status chip reports it */ }
    } catch {
      setNativeError('Key OS credential store-এ সংরক্ষণ করা যায়নি।')
    } finally {
      setKeySaving(false)
    }
  }

  async function removeKey() {
    if (!inTauri || keySaving) return
    setKeySaving(true)
    setNativeError(null)
    try {
      await invoke('remove_gemini_api_key')
      setRelayReady(false)
      setApiKeyDraft('')
      setConsented(false)
      try { await invoke('sidecar_restart') } catch { /* the status chip reports it */ }
    } catch {
      setNativeError('OS credential store থেকে key সরানো যায়নি।')
    } finally {
      setKeySaving(false)
    }
  }

  function beginEdit(index: number) {
    setEditingIndex(index)
    setEditDraft(lines[index]?.text ?? '')
  }

  function saveEdit(index: number) {
    const text = editDraft.trim()
    if (!text) return
    setLines((previous) => previous.map((line, i) => (i === index ? { ...line, text } : line)))
    setEditingIndex(null)
  }

  // The speech transcript is shown to the user before this button appears.
  // Clicking it is an explicit confirmation to submit that exact visible text as
  // user intent. It goes through the normal UserCommand policy/approval pipeline;
  // destructive/high-impact actions still require the separate ApprovalCard.
  async function sendAsCommand(index: number) {
    const line = lines[index]
    const value = line?.text.trim() ?? ''
    if (!value || line?.role !== 'user' || sendingIndex !== null) return
    setSendingIndex(index)
    setCommandResult(null)
    setHandled(new Set())
    try {
      const r = await transport.call<CommandResult>('UserCommand', {
        text: value, lang: detectCommandLanguage(value), untrusted_source: false, persona_id: personaId,
        ...(sessionId ? { session_id: sessionId } : {}),
      })
      if (r.ok && r.result) {
        setCommandResult(r.result)
        if (r.result.session_id) setSessionId(r.result.session_id)
      } else {
        setCommandResult({
          task_id: '', state: 'failed',
          error: r.error ?? { code: 'E_TOOL_FAILED', message: '' },
        })
      }
    } catch {
      setCommandResult({
        task_id: '', state: 'failed',
        error: { code: 'E_TOOL_FAILED', message: 'রানটাইমের সাথে সংযোগ হয়নি' },
      })
    } finally {
      setSendingIndex(null)
    }
  }

  // Typed intent from this screen: explicit user text through the same UserCommand
  // path as the home chat. Typed input is trusted intent (a voice transcript is not).
  async function sendTyped(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = composeDraft.trim()
    if (!value || composeBusy) return
    setComposeDraft('')
    setComposeBusy(true)
    setCommandResult(null)
    setHandled(new Set())
    try {
      const r = await transport.call<CommandResult>('UserCommand', {
        text: value, lang: detectCommandLanguage(value), persona_id: personaId,
        ...(sessionId ? { session_id: sessionId } : {}),
      })
      if (r.ok && r.result) {
        setCommandResult(r.result)
        if (r.result.session_id) setSessionId(r.result.session_id)
      } else {
        setCommandResult({
          task_id: '', state: 'failed',
          error: r.error ?? { code: 'E_TOOL_FAILED', message: '' },
        })
      }
    } catch {
      setCommandResult({
        task_id: '', state: 'failed',
        error: { code: 'E_TOOL_FAILED', message: 'রানটাইমের সাথে সংযোগ হয়নি' },
      })
    } finally {
      setComposeBusy(false)
    }
  }

  async function decide(approvalId: string, decision: 'approve' | 'reject') {
    setHandled((previous) => new Set(previous).add(approvalId))
    try {
      const r = await transport.call<CommandResult>('ConfirmResult', { approval_id: approvalId, decision })
      if (!r.ok) {
        setHandled((previous) => { const n = new Set(previous); n.delete(approvalId); return n })
        return
      }
      if (r.result) setCommandResult(r.result)
    } catch {
      setHandled((previous) => { const n = new Set(previous); n.delete(approvalId); return n })
    }
  }

  async function begin() {
    if (!consented || !canUseVoice || launching) return
    setLines([])
    setEditingIndex(null)
    setNativeError(null)
    setConsented(false)
    if (inTauri && !devRelay) {
      setLaunching(true)
      try {
        // v10.0 — the voice picked in Settings → Providers drives the live
        // session (read from the Gen-1 settings store; never shadows `voice`).
        let voiceName: string | undefined
        try {
          const raw = JSON.parse(localStorage.getItem('aura.gen1.v1') ?? '{}')
          const v = raw?.settings?.providers?.geminiLive?.voice
          if (typeof v === 'string' && v.trim()) voiceName = v.trim()
        } catch { /* default voice */ }
        const session = voiceName
          ? await invoke<NativeVoiceToken>('create_gemini_live_token', { voice: voiceName })
          : await invoke<NativeVoiceToken>('create_gemini_live_token')
        const endpoint = new URL(session.websocketUrl)
        endpoint.searchParams.set('access_token', session.token)
        voice.start({ url: endpoint.href, direct: true, setup: session.setup, muted: pttEnabled })
      } catch {
        setNativeError('Gemini Live token তৈরি হয়নি। সংরক্ষিত API key ও Gemini Live access যাচাই করুন।')
      } finally {
        setLaunching(false)
      }
      return
    }
    voice.start({ muted: pttEnabled })
  }

  return (
    <section className="card voice-panel" aria-labelledby="voice-title">
      <header className="voice-head">
        <div>
          <h2 id="voice-title">লাইভ ভয়েস</h2>
          <p>দুই-মুখী বাংলা/ইংরেজি কথোপকথন · transcript দেখে «কমান্ড হিসেবে পাঠান» চাপলে AURA সেই লেখাটি চালাবে; একই নীতি ও অনুমোদন প্রযোজ্য—ঝুঁকিপূর্ণ কাজের আগে আলাদা অনুমোদন লাগবে।</p>
        </div>
        <span className={'voice-status ' + voice.status} role="status">
          {statusText[voice.status]}{voice.muted && voice.status === 'connected' ? ' · মাইক বন্ধ' : ''}
        </span>
      </header>

      <div className="voice-disclosure">
        <b>গোপনীয়তা ও খরচ:</b> সম্মতি দিয়ে Start চাপলে মাইক্রোফোন চালু হবে; অডিও ও transcript সরাসরি Google Gemini Live API-তে যাবে এবং usage charge হতে পারে। Tauri-তে দীর্ঘমেয়াদি API key OS credential store-এ থাকে; browser-এ শুধু একবার ব্যবহারযোগ্য সীমাবদ্ধ token যায়। Development preview-তে key Vite server-এর environment-এ থাকে।
      </div>
      {pttEnabled && inTauri && <p className="voice-ptt-note" role="status">
        Push-to-talk সক্রিয়: {pttShortcut} ধরে রাখলে শুধু এই সম্মতিপ্রাপ্ত live session-এ মাইক খুলবে; ছাড়লে মাইক বন্ধ হবে। Shortcut voice session শুরু বা background recording চালু করে না।
      </p>}

      {!devRelay && !inTauri && <p className="voice-notice">এই preview-তে voice relay নেই; Tauri desktop app-এ চালান।</p>}
      {(devRelay || inTauri) && relayReady === null && <p className="voice-notice" role="status">ভয়েস সংযোগ যাচাই হচ্ছে…</p>}
      {devRelay && relayReady === false && <p className="voice-notice" role="status">Vite server-এ <code>GEMINI_API_KEY</code> নেই বা voice relay চালু নয়। Key browser-এ দেবেন না; server environment-এ সেট করুন।</p>}
      {inTauri && !devRelay && (
        <div className="voice-key-setup">
          {relayReady === true
            ? <p className="voice-notice" role="status">Gemini API key এই ডিভাইসের OS credential store-এ সংরক্ষিত আছে; key-টি UI-তে ফেরত পড়া হয় না।</p>
            : <p className="voice-notice" role="status">Gemini API key দিতে হবে। এটি শুধু OS credential store-এ সংরক্ষিত হবে।</p>}
          <form className="voice-key-form" onSubmit={(event) => void saveKey(event)}>
            <label htmlFor="gemini-api-key">Gemini API key</label>
            <input
              id="gemini-api-key"
              type="password"
              autoComplete="off"
              spellCheck={false}
              maxLength={512}
              value={apiKeyDraft}
              onChange={(event) => setApiKeyDraft(event.target.value)}
              placeholder="AIza…"
              aria-label="Gemini API key"
            />
            <div className="voice-controls">
              <button className="btn" type="submit" disabled={keySaving || apiKeyDraft.trim().length < 20}>
                {keySaving ? 'সংরক্ষণ হচ্ছে…' : 'OS-এ সুরক্ষিতভাবে সংরক্ষণ'}
              </button>
              {relayReady === true && <button className="btn danger" type="button" disabled={keySaving} onClick={() => void removeKey()}>সংরক্ষিত key মুছুন</button>}
            </div>
          </form>
        </div>
      )}
      {(devRelay || inTauri) && canStart && (
        <label className="voice-consent">
          <input type="checkbox" checked={consented} onChange={(e) => setConsented(e.target.checked)} />
          <span>আমি বুঝেছি—এই কলের জন্য অডিও Google Gemini Live API-তে পাঠাতে সম্মতি দিচ্ছি।</span>
        </label>
      )}
      {(nativeError || voice.error) && <p className="voice-error" role="alert">{nativeError ?? `ভয়েস সংযোগে সমস্যা: ${voice.error}`}</p>}

      <div className="voice-controls">
        {canStart ? (
          <button className="btn primary" disabled={!consented || !canUseVoice || launching} onClick={() => void begin()}>
            {launching ? 'নিরাপদ সংযোগ তৈরি হচ্ছে…' : 'কথা শুরু করুন'}
          </button>
        ) : (
          <>
            {pttEnabled && inTauri
              ? <span className="voice-ptt-state" role="status">{pttPressed ? 'Shortcut ধরা আছে' : 'Shortcut ছাড়া মাইক বন্ধ'}</span>
              : <button className="btn" disabled={voice.status !== 'connected'} onClick={() => voice.setMuted(!voice.muted)}>
                  {voice.muted ? 'মাইক চালু করুন' : 'মাইক বন্ধ করুন'}
                </button>}
            <button className="btn danger" disabled={voice.status === 'stopping'} onClick={voice.stop}>কল শেষ করুন</button>
          </>
        )}
        {voice.playbackBlocked && <button className="btn" onClick={voice.resumePlayback}>আওয়াজ চালু করুন</button>}
      </div>
      <audio ref={voice.audioRef} className="voice-audio" />

      <div className="voice-transcript" aria-live="polite">
        <h3>কথোপকথনের transcript</h3>
        <form className="voice-compose" onSubmit={(e) => void sendTyped(e)}>
          <input
            type="text"
            aria-label="AURA-কে কমান্ড লিখুন"
            placeholder="এখানে লিখুন — যেমন: ইউটিউব খোলো, ভলিউম কম করো, রূপসাগর গান চালাও"
            value={composeDraft}
            onChange={(event) => setComposeDraft(event.target.value)}
            maxLength={2000}
          />
          <button className="btn primary" type="submit" disabled={!composeDraft.trim() || composeBusy}>
            {composeBusy ? 'পাঠানো হচ্ছে…' : 'পাঠান'}
          </button>
        </form>
        <p className="voice-compose-hint">
          AURA পারে: ইউটিউব/ওয়েবসাইট খোলা, গান চালানো, অ্যাপ খোলা, ভলিউম কম-বাড়ানো, সেটিংস খোলা, ব্রাউজার ট্যাব-তালিকা, স্ট্যাটাস দেখা। ফল নিচে «কমান্ডের ফল»-এ আসবে।
        </p>
        {lines.length === 0 ? <p>কথা শুরু হলে এখানে transcript দেখা যাবে।</p> : (
          <ol>{lines.map((line, i) => <li key={`${line.role}-${i}`} className={line.role}>
            <b>{line.role === 'user' ? 'আপনি' : 'AURA'}</b>
            {editingIndex === i ? (
              <span className="voice-transcript-edit">
                <textarea
                  aria-label={`লাইন ${i + 1} সংশোধন`}
                  rows={2}
                  maxLength={2000}
                  value={editDraft}
                  onChange={(event) => setEditDraft(event.target.value)}
                />
                <span className="voice-transcript-edit-actions">
                  <button className="btn" type="button" disabled={!editDraft.trim()} onClick={() => saveEdit(i)}>সংরক্ষণ</button>
                  <button className="btn" type="button" onClick={() => setEditingIndex(null)}>বাতিল</button>
                </span>
              </span>
            ) : (
              <>
                <span>{line.text}</span>
                <span className="voice-transcript-actions">
                  <button
                    className="voice-transcript-edit-btn"
                    type="button"
                    aria-label={`লাইন ${i + 1} সংশোধন করুন`}
                    onClick={() => beginEdit(i)}
                  >সংশোধন</button>
                  {line.role === 'user' && (
                    <button
                      className="voice-transcript-cmd-btn"
                      type="button"
                      aria-label={`লাইন ${i + 1} কমান্ড হিসেবে পাঠান`}
                      disabled={sendingIndex !== null}
                      onClick={() => void sendAsCommand(i)}
                    >{sendingIndex === i ? 'পাঠানো হচ্ছে…' : 'কমান্ড হিসেবে পাঠান'}</button>
                  )}
                </span>
              </>
            )}
          </li>)}</ol>
        )}
        {commandResult && (
          <div className="voice-command-result" aria-live="polite">
            <h4>কমান্ডের ফল</h4>
            <p className="voice-command-state">
              {stateBn(commandResult.state)}
              {commandResult.plan ? ` · পরিকল্পনা ${commandResult.plan.steps.length} ধাপ` : ''}
            </p>
            {commandResult.error && (
              <p role="alert" className="voice-command-error">
                {commandResult.error.code}
                {commandResult.error.message || errorHint(commandResult.error.code)
                  ? `: ${commandResult.error.message ?? errorHint(commandResult.error.code)}`
                  : ''}
              </p>
            )}
            {commandResult.plan?.steps.map((step, i) => (
              <p key={`${step.verb}-${i}`} className="voice-command-step">
                <b>{step.verdict}</b> {step.verb}{step.why ? ` — ${step.why}` : ''}
              </p>
            ))}
            {commandResult.plan && (commandResult.plan.blocked.length > 0 || commandResult.plan.denied > 0) && (
              <p className="voice-command-step">
                ব্লক: {commandResult.plan.blocked.join(', ') || '—'} · নিষিদ্ধ: {commandResult.plan.denied}
              </p>
            )}
            {(commandResult.approvals ?? [])
              .filter((approval) => !handled.has(approval.approval_id))
              .map((approval, index, all) => (
                <ApprovalCard
                  key={approval.approval_id}
                  approval={approval}
                  index={index}
                  total={all.length}
                  onDecide={(id, decision) => void decide(id, decision)}
                />
              ))}
            {commandResult.evidence && (
              <p className="voice-command-step">✓ {commandResult.evidence.verb}</p>
            )}
          </div>
        )}
        <div ref={endRef} />
      </div>
    </section>
  )
}
