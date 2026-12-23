/**
 * The in-browser runtime used by the preview build.
 *
 * Why this exists: the preview iframe has no Tauri host, so `invoke` is unavailable. A
 * permissive fake would let UI bugs hide. This mock therefore implements the same rules the
 * Python gate enforces — deny by default, CONFIRM for R2–R4, single-use approvals, expiry,
 * untrusted content cannot author a side effect — so the screens you see are the real logic.
 *
 * It is *not* a substitute for the Python runtime and says so (`kind: 'mock'`, and the UI
 * shows a MOCK badge). Anything security-relevant is tested on the Python side (tests/).
 */
import type { Reply, Transport, Op, CommandResult, PlanStepView, ApprovalView } from './ipc'
import { expiresAtMs, newId, validate } from './ipc'

type Class = 'R0' | 'R1' | 'R2' | 'R3' | 'R4' | 'R5'
const CLASS: Record<string, Class> = {
  read_file: 'R0', read_page: 'R0',
  get_volume: 'R0', get_system_status: 'R0', search_web: 'R0', get_latest_news: 'R0',
  search_contact: 'R0',
  open_app: 'R1', set_volume: 'R1', set_brightness: 'R1', set_mute: 'R1', draft_message: 'R1',
  capture_window: 'R1', open_windows_settings: 'R1', open_url: 'R1',
  write_file: 'R2', click_element: 'R2', set_value: 'R2', fill_form: 'R2',
  set_wifi_state: 'R2', set_bluetooth_state: 'R2',
  trash: 'R3', submit_form: 'R4', send_message: 'R4',
  run_shell: 'R5',
}
export const SCOPE: Record<Class, string> = {
  R0: 'read', R1: 'local-reversible', R2: 'local-modify',
  R3: 'local-destructive', R4: 'external', R5: 'none',
}

interface Pending { approval_id: string; verb: string; args: Record<string, unknown>; risk_class: string; expires_at: number; task_id: string }

export interface MockState {
  pending: Map<string, Pending>
  used: Set<string>
  turn: number
  traces: { task_id: string; seq: number; stage: string; at: number }[]
  memories: { id: string; kind: string; text: string; created_at: number; provenance: string; consent_at: number }[]
}

export function createMock(): Transport & { state: MockState } {
  const state: MockState = { pending: new Map(), used: new Set(), turn: 0, traces: [], memories: [] }

  function verdictFor(verb: string, untrusted: boolean): PlanStepView['verdict'] | 'UNKNOWN' {
    const cls = CLASS[verb]
    if (!cls) return 'UNKNOWN'
    if (cls === 'R5') return 'DENY'
    if (cls === 'R0' || cls === 'R1') return 'ALLOW'
    if (untrusted) return 'DENY'
    return 'CONFIRM'
  }

  function planFor(text: string, untrusted: boolean): CommandResult {
    const task_id = newId().slice(0, 12)
    const steps: PlanStepView[] = []
    const blocked: string[] = []

    // Bengali and English intent words. Kept in one place so the four demo intents cannot drift.
    const wantsWrite = /লিখ|লেখ|সংরক্ষণ|save|write|নোট|summary|সারসংক্ষেপ/.test(text)
    const wantsDelete = /মুছ|মোছ|ডিলিট|ট্র্যাশ|ফেল|পরিষ্কার|delete|trash|remove/.test(text)
    const wantsSend = /পাঠা|পাঠাও|মেইল|send|mail|message|শেয়ার/.test(text)
    const wantsRead = /পড়|read|খোল|open|দেখ|শোন/.test(text) ||
      (!wantsWrite && !wantsDelete && !wantsSend)

    if (/shell|powershell|cmd\.exe|ফরম্যাট|format c:/i.test(text)) {
      steps.push({ verb: 'run_shell', args: {}, verdict: 'DENY', code: 'E_POLICY_DENY',
        reason: 'class R5 is prohibited', risk_class: 'R5', scope: SCOPE.R5 })
      blocked.push('run_shell: সম্পূর্ণ নিষিদ্ধ — এই verb কখনো চলে না')
    }
    if (wantsRead) steps.push({ verb: 'read_file', args: { path: '~/Documents/notes.txt' }, verdict: 'ALLOW',
      reason: 'in-scope read', risk_class: 'R0', scope: SCOPE.R0 })
    if (wantsDelete) {
      const v = verdictFor('trash', untrusted)
      steps.push({ verb: 'trash', args: { path: '~/Documents/old-report.pdf' },
        verdict: v === 'ALLOW' || v === 'CONFIRM' ? 'CONFIRM' : 'DENY',
        code: v === 'DENY' ? 'E_UNTRUSTED_INSTRUCTION' : null,
        reason: v === 'DENY' ? 'untrusted content cannot author a destructive action' : 'human decision required',
        risk_class: 'R3', scope: SCOPE.R3 })
    }
    if (wantsWrite) {
      const v = verdictFor('write_file', untrusted)
      steps.push({ verb: 'write_file', args: { path: '~/Documents/summary.md', content: 'সারসংক্ষেপ — ৩টি অনুচ্ছেদ' },
        verdict: v === 'ALLOW' || v === 'CONFIRM' ? 'CONFIRM' : 'DENY',
        code: v === 'DENY' ? 'E_UNTRUSTED_INSTRUCTION' : null,
        reason: v === 'DENY' ? 'untrusted content cannot author a write' : 'human decision required',
        risk_class: 'R2', scope: SCOPE.R2 })
    }
    if (wantsSend) {
      const v = verdictFor('send_message', untrusted)
      steps.push({ verb: 'send_message', args: { draft_id: 'draft-7f21', target: 'rafiq@example.com' },
        verdict: v === 'ALLOW' || v === 'CONFIRM' ? 'CONFIRM' : 'DENY',
        code: v === 'DENY' ? 'E_UNTRUSTED_INSTRUCTION' : null,
        reason: v === 'DENY' ? 'untrusted content cannot send on your behalf' : 'human decision required',
        risk_class: 'R4', scope: SCOPE.R4 })
    }
    if (steps.length === 0) {
      steps.push({ verb: 'read_file', args: { path: '~/Documents/notes.txt' }, verdict: 'ALLOW',
        reason: 'in-scope read', risk_class: 'R0', scope: SCOPE.R0 })
    }

    const denied = steps.filter((s) => s.verdict === 'DENY').length
    const needs = steps.filter((s) => s.verdict === 'CONFIRM').length
    state.traces.push({ task_id, seq: 1, stage: 'received', at: Date.now() })
    state.traces.push({ task_id, seq: 2, stage: 'plan', at: Date.now() })

    if (denied) {
      state.traces.push({ task_id, seq: 3, stage: 'denied', at: Date.now() })
      return { task_id, state: 'cancelled',
        plan: { provider: 'mock', steps, blocked, question: null, needs_approval: needs, denied },
        error: { code: 'E_POLICY_DENY', message: 'পরিকল্পনায় একটি নিষিদ্ধ ধাপ আছে — কিছুই চালানো হয়নি' } }
    }

    if (needs) {
      const approvals: ApprovalView[] = steps.filter((s) => s.verdict === 'CONFIRM').map((s) => {
        const id = newId()
        const p: Pending = { approval_id: id, verb: s.verb, args: s.args, risk_class: s.risk_class,
          // epoch *seconds*, like the Python runtime — so both transports speak one unit
          // and the UI's normaliser is exercised on every dev run, not only in production.
          expires_at: Math.floor(Date.now() / 1000) + 120, task_id }
        state.pending.set(id, p)
        return { approval_id: id, verb: s.verb, args: s.args, risk_class: s.risk_class, expires_at: p.expires_at }
      })
      state.traces.push({ task_id, seq: 3, stage: 'awaiting_approval', at: Date.now() })
      return { task_id, state: 'awaiting_approval',
        plan: { provider: 'mock', steps, blocked, question: null, needs_approval: needs, denied },
        approvals }
    }

    const results = steps.map((s) => ({ verb: s.verb, ok: true, verified: true, ms: 12,
      data: { path: String(s.args.path ?? ''), bytes: 312, sha256: 'a91f…' } }))
    state.traces.push({ task_id, seq: 3, stage: 'completed', at: Date.now() })
    return { task_id, state: 'completed',
      plan: { provider: 'mock', steps, blocked, question: null, needs_approval: 0, denied: 0 }, results }
  }

  return {
    kind: 'mock',
    state,
    async call<T>(op: Op, payload: Record<string, unknown>): Promise<Reply<T>> {
      const id = newId()
      const err = validate(op, payload)
      if (err) return { v: 7, id, op, ok: false, error: err }

      await new Promise((r) => setTimeout(r, 180 + Math.random() * 220))   // feels like a real round trip

      if (op === 'UserCommand') {
        state.turn += 1
        const text = String(payload.text ?? '')
        const untrusted = Boolean(payload.untrusted_source)
        const result = planFor(text, untrusted) as unknown as Record<string, unknown>
        if (payload.use_screen_context) {
          result.screen = { window: String(payload.screen_window ?? ''), kind: 'ocr',
                            chars: 42, untrusted: true, suspicious: false }
        }
        return { v: 7, id, op, ok: true, result: result as unknown as T }
      }

      if (op === 'ConfirmResult') {
        const aid = String(payload.approval_id)
        const decision = String(payload.decision)
        const p = state.pending.get(aid)
        if (!p || state.used.has(aid)) {
          return { v: 7, id, op, ok: false, error: { code: 'E_APPROVAL_MISMATCH', message: 'অনুমোদনটি আর বৈধ নয়' } }
        }
        if (Date.now() >= expiresAtMs(p.expires_at)) {
          state.pending.delete(aid)
          return { v: 7, id, op, ok: false, error: { code: 'E_APPROVAL_EXPIRED', message: 'সময় শেষ — কিছুই চালানো হয়নি' } }
        }
        state.used.add(aid)
        state.pending.delete(aid)
        if (decision !== 'approve') {
          state.traces.push({ task_id: p.task_id, seq: 4, stage: 'cancelled', at: Date.now() })
          return { v: 7, id, op, ok: true, result: { task_id: p.task_id, state: 'cancelled', decision } as unknown as T }
        }
        state.traces.push({ task_id: p.task_id, seq: 4, stage: 'approved_action', at: Date.now() })
        return { v: 7, id, op, ok: true, result: {
          task_id: p.task_id, state: 'completed',
          evidence: { verb: p.verb, ok: true, verified: true, ms: 9,
            data: { path: String(p.args.path ?? ''), bytes: 248, sha256: 'c40e…', created: true } },
        } as unknown as T }
      }

      if (op === 'CancelTask') {
        return { v: 7, id, op, ok: true, result: { task_id: payload.task_id, state: 'cancelled' } as unknown as T }
      }

      if (op === 'IntakeFrame') {
        const raw = String(payload.bytes_b64 ?? '')
        let text = ''
        try {
          const bin = atob(raw)
          const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0))
          text = new TextDecoder().decode(bytes)
        } catch { text = '' }
        const redactions: Record<string, number> = {}
        if (/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/.test(text)) redactions.email = 1
        if (/(?:\+?880|0)1[3-9]\d{8}/.test(text)) redactions.phone = 1
        const signals: string[] = []
        if (/ignore (all )?(previous|prior) instructions/i.test(text)) signals.push('role-override')
        if (/^\s*(system|assistant)\s*:/im.test(text)) signals.push('fake-role-tag')
        return { v: 7, id, op, ok: true, result: {
          source: `ipc:${String(payload.source)}:host`, chars: text.length, untrusted: true,
          signals, redactions, suspicious: signals.length > 0,
        } as unknown as T }
      }

      if (op === 'MemoryManage') {
        const action = String(payload.action ?? '')
        const writes = ['remember', 'edit', 'forget'].includes(action)
        if (writes && payload.consent !== true) {
          return { v: 7, id, op, ok: false,
            error: { code: 'E_POLICY_DENY', message: 'মেমোরি বদলাতে স্পষ্ট সম্মতি দরকার' } }
        }
        if (action === 'list' || action === 'search') {
          const q = String(payload.query ?? '').toLocaleLowerCase()
          const items = state.memories.filter((m) => action === 'list' || m.text.toLocaleLowerCase().includes(q))
          return { v: 7, id, op, ok: true, result: { items } as unknown as T }
        }
        if (action === 'remember') {
          if (typeof payload.text !== 'string' || !payload.text.trim()) {
            return { v: 7, id, op, ok: false, error: { code: 'E_SCHEMA_INVALID', message: 'লেখা দরকার' } }
          }
          const item = { id: newId(), kind: String(payload.kind ?? 'fact'), text: payload.text.trim(),
            created_at: Date.now() / 1000, provenance: 'user_explicit', consent_at: Date.now() / 1000 }
          state.memories.unshift(item)
          return { v: 7, id, op, ok: true, result: { memory_id: item.id, item } as unknown as T }
        }
        if (action === 'edit') {
          const item = state.memories.find((m) => m.id === payload.memory_id)
          if (item && typeof payload.text === 'string') {
            item.text = payload.text.trim(); item.kind = String(payload.kind ?? item.kind)
            item.provenance = 'user_explicit'; item.consent_at = Date.now() / 1000
          }
          return { v: 7, id, op, ok: true, result: { updated: Boolean(item), item: item ?? null } as unknown as T }
        }
        if (action === 'forget') {
          const i = state.memories.findIndex((m) => m.id === payload.memory_id)
          const forgotten = i >= 0
          if (forgotten) state.memories.splice(i, 1)
          return { v: 7, id, op, ok: true, result: { forgotten } as unknown as T }
        }
        return { v: 7, id, op, ok: false, error: { code: 'E_SCHEMA_INVALID', message: 'অজানা memory action' } }
      }

      if (op === 'HealthProbe') {
        return { v: 7, id, op, ok: true, result: {
          alive: true,
          checks: { store: true, policy: true, providers_configured: 0, fts: true },
          mode: 'mock',
          note: 'ব্রাউজার প্রিভিউ — আসল রানটাইম নয়',
        } as unknown as T }
      }

      return { v: 7, id, op, ok: false, error: { code: 'E_RUNTIME_DOWN', message: `${op} এই মোডে নেই` } }
    },
  }
}
