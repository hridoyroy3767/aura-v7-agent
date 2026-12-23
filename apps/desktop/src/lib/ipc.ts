/**
 * The only way the UI touches the runtime.
 *
 * Two transports, one interface:
 *  1. `bridge()` — Tauri `invoke`, when the app runs inside the desktop host.
 *  2. `mock()`   — in-memory runtime for the browser preview, because the preview has no
 *                  Tauri host. The mock runs the *same* rules (approval required for R2+,
 *                  every action needs a token, decisions are single-use) so a UI bug cannot
 *                  be hidden behind a permissive fake.
 *
 * Contract: contracts/ipc.schema.json — 10 ops, unknown fields rejected, `v` must be 7.
 */
export const PERSONA_IDS = ['friendly_clear', 'concise', 'detailed'] as const
export type PersonaId = typeof PERSONA_IDS[number]

export type Op =
  | 'UserCommand' | 'ConfirmResult' | 'CancelTask' | 'HealthProbe'
  | 'IntakeFrame' | 'PlanStep' | 'ActionResult' | 'UpdateOffer' | 'MemoryManage'
  | 'ToolInvoke'

export interface Envelope<T = unknown> {
  v: 7
  id: string
  op: Op
  payload: T
  token: string
  deadline_ms: number
}

export interface BridgeError { code: string; message?: string; retryable?: boolean }

export interface Reply<T = unknown> {
  v: 7
  id: string
  op?: Op
  ok: boolean
  result?: T
  error?: BridgeError
}

export interface PlanStepView {
  verb: string
  args: Record<string, unknown>
  why?: string
  verdict: 'ALLOW' | 'CONFIRM' | 'DENY'
  code?: string | null
  reason?: string
  risk_class: string
  scope: string
}

export interface ApprovalView {
  approval_id: string
  verb: string
  args: Record<string, unknown>
  risk_class: string
  expires_at: number
}

export interface CommandResult {
  task_id: string
  session_id?: string
  state: string
  plan?: { provider: string; steps: PlanStepView[]; blocked: string[]; question?: string | null; needs_approval: number; denied: number }
  approvals?: ApprovalView[]
  results?: { verb: string; ok: boolean; data: Record<string, unknown>; ms: number; verified: boolean }[]
  evidence?: { verb: string; ok: boolean; data: Record<string, unknown>; ms: number; verified: boolean }
  error?: { code: string; message?: string; retryable?: boolean }
  /** Present when the command carried consented screen context (G2). */
  screen?: { window: string; kind?: string; chars: number; untrusted?: boolean; suspicious?: boolean }
  /** Present after a search verb: one citation-locked model answer over the fetched
   *  rows (research layer). `answer: null` means no model was available — the raw
   *  rows in `results` remain the answer of record, never a fabricated summary. */
  research?: { answer: string | null; rows: number; provider?: string | null }
}

export interface MemoryItem {
  id: string
  kind: 'fact' | 'preference' | 'project' | 'other'
  text: string
  source_turn?: number | null
  created_at: number
  provenance: 'user_explicit' | 'legacy' | string
  consent_at?: number | null
}

export interface MemoryManageResult {
  items?: MemoryItem[]
  item?: MemoryItem | null
  memory_id?: string
  updated?: boolean
  forgotten?: boolean
}

export interface Transport {
  readonly kind: 'tauri' | 'mock' | 'runtime'
  call<T = unknown>(op: Op, payload: Record<string, unknown>): Promise<Reply<T>>
}

const OP_SCHEMA: Record<Op, { required: string[]; allowed: string[] }> = {
  UserCommand: { required: ['text'], allowed: ['text', 'lang', 'session_id', 'untrusted_source', 'persona_id', 'use_memory_context', 'memory_ids', 'use_screen_context', 'screen_window'] },
  ConfirmResult: { required: ['approval_id', 'decision'], allowed: ['approval_id', 'decision', 'note'] },
  CancelTask: { required: ['task_id'], allowed: ['task_id'] },
  HealthProbe: { required: [], allowed: ['deep'] },
  IntakeFrame: { required: ['source', 'bytes_b64'], allowed: ['source', 'bytes_b64', 'meta'] },
  PlanStep: { required: ['task_id', 'verb', 'args'], allowed: ['task_id', 'verb', 'args'] },
  ActionResult: { required: ['task_id', 'verb', 'ok', 'evidence'], allowed: ['task_id', 'verb', 'ok', 'evidence', 'error'] },
  UpdateOffer: { required: ['version', 'sha256', 'signature'], allowed: ['version', 'sha256', 'signature', 'notes_url'] },
  MemoryManage: { required: ['action'], allowed: ['action', 'query', 'text', 'kind', 'memory_id', 'consent'] },
  ToolInvoke: { required: ['verb', 'args'], allowed: ['verb', 'args'] },
}

/** Mirror of the runtime's envelope rule: reject, do not ignore. */
export function validate(op: Op, payload: Record<string, unknown>): BridgeError | null {
  const spec = OP_SCHEMA[op]
  if (!spec) return { code: 'E_SCHEMA_INVALID', message: `unknown op ${op}` }
  const missing = spec.required.filter((k) => !(k in payload))
  if (missing.length) return { code: 'E_SCHEMA_INVALID', message: `missing: ${missing.join(', ')}` }
  const unknown = Object.keys(payload).filter((k) => !spec.allowed.includes(k))
  if (unknown.length) return { code: 'E_SCHEMA_INVALID', message: `unknown field: ${unknown.join(', ')}` }
  if (op === 'UserCommand' && payload.persona_id !== undefined &&
      !PERSONA_IDS.includes(payload.persona_id as PersonaId)) {
    return { code: 'E_SCHEMA_INVALID', message: 'persona_id is not a supported profile' }
  }
  if (op === 'UserCommand') {
    const ids = payload.memory_ids
    const enabled = payload.use_memory_context === true
    if (payload.use_memory_context !== undefined && typeof payload.use_memory_context !== 'boolean') {
      return { code: 'E_SCHEMA_INVALID', message: 'use_memory_context must be boolean' }
    }
    if (ids !== undefined && (!Array.isArray(ids) || ids.length < 1 || ids.length > 3 ||
        ids.some((id) => typeof id !== 'string' || id.length < 1 || id.length > 80) ||
        new Set(ids).size !== ids.length)) {
      return { code: 'E_SCHEMA_INVALID', message: 'memory_ids must contain 1–3 unique bounded IDs' }
    }
    if ((ids !== undefined) !== enabled) {
      return { code: 'E_SCHEMA_INVALID', message: 'selected memory IDs require explicit per-request consent' }
    }
  }
  return null
}

export function newId(): string {
  return crypto.randomUUID?.() ?? `id-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

export function envelope<T>(op: Op, payload: T, token: string, deadline = 15_000): Envelope<T> {
  return { v: 7, id: newId(), op, payload, token, deadline_ms: deadline }
}

/** Tauri transport: thin, no logic. The runtime owns the behaviour. */
export function tauriTransport(): Transport | null {
  const invoke = (globalThis as unknown as { __TAURI__?: { core?: { invoke?: Function }, invoke?: Function } }).__TAURI__
  const fn = invoke?.core?.invoke ?? invoke?.invoke
  if (!fn) return null
  return {
    kind: 'tauri',
    async call(op, payload) {
      const err = validate(op, payload)
      if (err) return { v: 7, id: newId(), op, ok: false, error: err }
      try {
        // The Rust host returns the *result* or throws the error *code* (see bridge.rs).
        const result = await (fn as Function)('ipc_call', { op, payload })
        return { v: 7, id: newId(), op, ok: true, result }
      } catch (e) {
        const s = typeof e === 'string' ? e : e instanceof Error ? e.message : String(e ?? '')
        const m = /\bE_[A-Z_]+/.exec(s)
        // A rejection with no E_ code is a transport failure (the Rust host shapes
        // those as E_RUNTIME_DOWN: … since the pipe fix) — never surface a raw
        // Win32 string as if it were an error code.
        return { v: 7, id: newId(), op, ok: false, error: { code: m ? m[0] : 'E_RUNTIME_DOWN', retryable: !m } }
      }
    },
  }
}

/**
 * A plain-language next step for the codes users actually hit. The Rust host crosses the
 * language boundary with a bare code (the message never survives), so the UI shows this
 * instead of a blank. Null means: use the caller's default copy.
 */
export function errorHint(code: string): string | null {
  if (code === 'E_TIMEOUT') return 'AI মডেল সময়মতো উত্তর দেয়নি — নেটওয়ার্ক ধীর হতে পারে। সেটিংস → Providers → Timeout (s) ৬০ বা বেশি রাখুন, তারপর আবার চেষ্টা করুন। "ভলিউম কমাও", "ব্রাইটনেস কমাও", "ইউটিউব খোলো" জাতীয় কাজ নেটওয়ার্ক ছাড়াই চলে।'
  if (code === 'E_RUNTIME_DOWN') return 'রানটাইম চালু নেই — অ্যাপটা বন্ধ করে আবার খুলুন'
  if (code === 'E_TOOL_FAILED') return 'কাজটা করা যায়নি — "ডায়াগনস্টিক চালাও" বললে AURA নিজে সমস্যা খুঁজে দেখবে'
  if (code === 'E_POLICY_DENY') return 'নিরাপত্তা নীতি এই কাজটা আটকে দিয়েছে — অন্যভাবে করার উপায় জিজ্ঞেস করুন'
  if (code === 'E_APPROVAL_MISMATCH') return 'অনুমোদনটা মিলছে না বা মেয়াদ শেষ — আবার চেষ্টা করলে নতুন অনুমোদন চাইবে'
  if (code === 'E_SCHEMA_INVALID') return 'নির্দেশটা ঠিকমতো বোঝা যায়নি — অনুগ্রহ করে সহজ করে বলুন'
  if (code === 'E_VERIFY_FAILED') return 'কাজ হয়েছে কিন্তু যাচাই করা যায়নি — ফলাফলটা নিজে দেখে নিন'
  if (code === 'E_SCOPE_DENIED') return 'এটা AURA-র অনুমোদিত এলাকার বাইরে — অনুমতি সেটিংস থেকে দেখুন'
  if (code === 'E_STEP_BUDGET') return 'একবারে অনেক ধাপ হয়ে গেছে — কাজটা ছোট ভাগে ভেগে বলুন'
  if (code === 'E_PROVIDER_UNAVAILABLE') return 'AI মডেলের key যুক্ত হয়নি — সেটিংস → এআই ট্যাবে Gemini বা Grok key দিন। "ক্রোম খোলো", "ভলিউম বাড়াও" এরকম কমান্ড key ছাড়াই চলে'
  if (code === 'E_NO_BACKEND') return 'এই কাজের জন্য সিস্টেমের যন্ত্রপাতি পাওয়া যায়নি — "ডায়াগনস্টিক চালাও" বলে দেখুন'
  return null
}

/** Tauri rejects with whatever the command returned in Err(..) — here, a bare code string. */
export function errorCode(e: unknown): string {
  const s = typeof e === 'string' ? e : e instanceof Error ? e.message : String(e ?? '')
  const m = /\bE_[A-Z_]+/.exec(s)
  return m ? m[0] : (s || 'E_TOOL_FAILED')
}


/**
 * `expires_at` crosses the language boundary, so its unit has bitten us once already: the
 * Python runtime mints it from `time.time()` (epoch **seconds**), while the browser works in
 * milliseconds. Treating 1797245799 as ms puts the deadline in 1970 and every approval reads
 * "expired" the moment it arrives. One normaliser, both units accepted, no caller guesses.
 */
export function expiresAtMs(expires_at: number): number {
  // 1e12 ms is year 2001; 1e12 s is year 33658. Safe divider for any plausible timestamp.
  return expires_at < 1e12 ? expires_at * 1000 : expires_at
}
