/**
 * The only way the UI touches the runtime.
 *
 * Two transports, one interface:
 *  1. `bridge()` — Tauri `invoke`, when the app runs inside the desktop host.
 *  2. `mock()`   — outside the desktop host there is no agent engine; this transport says so
 *                  honestly on every call instead of pretending.
 *
 * Contract: contracts/ipc.schema.json — 12 ops, unknown fields rejected, `v` must be 7.
 */
export const PERSONA_IDS = ['friendly_clear', 'concise', 'detailed'] as const
export type PersonaId = typeof PERSONA_IDS[number]

export type Op =
  | 'UserCommand' | 'ConfirmResult' | 'CancelTask' | 'PauseTask' | 'ResumeTask' | 'HealthProbe' | 'TaskList'
  | 'IntakeFrame' | 'PlanStep' | 'ActionResult' | 'UpdateOffer' | 'MemoryManage'
  | 'ToolInvoke' | 'ScreenPreview' | 'SoulGet' | 'SoulPut'
  | 'SkillList' | 'SkillGet' | 'SkillImport' | 'SkillEnable' | 'SkillDisable'
  | 'SkillConfigure' | 'SkillDelete' | 'SkillHistory' | 'SkillDrafts'
  | 'SkillDraftApprove' | 'SkillDraftReject' | 'SkillExecute'
  | 'SkillMarketplace' | 'SkillMarketplaceInstall' | 'SkillSyncExport'
  | 'SkillSyncImport' | 'SkillExecutableTrust' | 'SkillExecutableSet'
  | 'McpServers' | 'McpAddServer' | 'McpRemoveServer' | 'McpServerAction' | 'McpConfigure' | 'McpReadResource'
  | 'VoiceEnroll' | 'VoiceVerify' | 'VoiceProfile'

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
  detail?: string | null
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
  PauseTask: { required: ['task_id'], allowed: ['task_id'] },
  ResumeTask: { required: ['task_id'], allowed: ['task_id'] },
  TaskList: { required: [], allowed: ['limit', 'task_id'] },
  HealthProbe: { required: [], allowed: ['deep'] },
  IntakeFrame: { required: ['source', 'bytes_b64'], allowed: ['source', 'bytes_b64', 'meta'] },
  PlanStep: { required: ['task_id', 'verb', 'args'], allowed: ['task_id', 'verb', 'args'] },
  ActionResult: { required: ['task_id', 'verb', 'ok', 'evidence'], allowed: ['task_id', 'verb', 'ok', 'evidence', 'error'] },
  UpdateOffer: { required: ['version', 'sha256', 'signature'], allowed: ['version', 'sha256', 'signature', 'notes_url'] },
  MemoryManage: { required: ['action'], allowed: ['action', 'query', 'text', 'kind', 'memory_id', 'consent', 'limit', 'automatic', 'categories', 'retention_days', 'energy', 'variation', 'rate'] },
  ToolInvoke: { required: ['verb', 'args'], allowed: ['verb', 'args'] },
  ScreenPreview: { required: [], allowed: [] },
  SoulGet: { required: [], allowed: [] },
  SoulPut: { required: [], allowed: ['name', 'identity', 'style', 'principles'] },
  SkillList: { required: [], allowed: [] },
  SkillGet: { required: ['id'], allowed: ['id'] },
  SkillImport: { required: ['path'], allowed: ['path', 'dry_run'] },
  SkillEnable: { required: ['id'], allowed: ['id'] },
  SkillDisable: { required: ['id'], allowed: ['id'] },
  SkillConfigure: { required: ['id', 'config'], allowed: ['id', 'config'] },
  SkillDelete: { required: ['id'], allowed: ['id'] },
  SkillHistory: { required: ['id'], allowed: ['id', 'limit'] },
  SkillDrafts: { required: [], allowed: [] },
  SkillDraftApprove: { required: ['id'], allowed: ['id'] },
  SkillDraftReject: { required: ['id'], allowed: ['id'] },
  SkillExecute: { required: ['id', 'goal'], allowed: ['id', 'goal', 'tool'] },
  SkillMarketplace: { required: ['url'], allowed: ['url'] },
  SkillMarketplaceInstall: { required: ['url', 'sha256'], allowed: ['url', 'sha256'] },
  SkillSyncExport: { required: ['path'], allowed: ['path'] },
  SkillSyncImport: { required: ['path'], allowed: ['path'] },
  SkillExecutableTrust: { required: ['id'], allowed: ['id'] },
  SkillExecutableSet: { required: ['enabled'], allowed: ['enabled'] },
  McpServers: { required: [], allowed: [] },
  McpAddServer: { required: ['config'], allowed: ['config', 'connect'] },
  McpRemoveServer: { required: ['server_id'], allowed: ['server_id'] },
  McpServerAction: { required: ['server_id', 'action'], allowed: ['server_id', 'action'] },
  McpConfigure: { required: ['server_id'], allowed: ['server_id', 'read_only', 'enabled', 'auto_connect'] },
  McpReadResource: { required: ['server_id', 'uri'], allowed: ['server_id', 'uri'] },
  VoiceEnroll: { required: ['samples'], allowed: ['samples'] },
  VoiceVerify: { required: ['audio'], allowed: ['audio'] },
  VoiceProfile: { required: [], allowed: ['action'] },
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
  if (code === 'E_TIMEOUT') return 'The AI model did not answer in time — your network is very slow or the provider is busy. Please try again — AURA waits up to 4 minutes for an answer. Commands like "volume down", "brightness down" and "open YouTube" run without any network.'
  if (code === 'E_RUNTIME_DOWN') return 'The runtime is not running — close and reopen the app'
  if (code === 'E_TOOL_FAILED') return 'The task could not be done — say "run diagnostics" and AURA will find the problem itself'
  if (code === 'E_POLICY_DENY') return 'A safety policy blocked this action — ask for another way to do it'
  if (code === 'E_APPROVAL_MISMATCH') return 'The approval does not match or has expired — trying again will request a fresh approval'
  if (code === 'E_SCHEMA_INVALID') return 'The instruction was not understood — please rephrase it more simply'
  if (code === 'E_VERIFY_FAILED') return 'The action ran but could not be verified — please check the result yourself'
  if (code === 'E_SCOPE_DENIED') return 'This is outside the area AURA may touch — review the permission settings'
  if (code === 'E_STEP_BUDGET') return 'That became too many steps at once — ask for the task in smaller pieces'
  if (code === 'E_PROVIDER_UNAVAILABLE') return 'No AI model key is configured — add a Gemini or Groq key in Settings → Providers. Commands like "open Chrome" and "volume up" work without any key'
  if (code === 'E_NO_BACKEND') return 'The system tooling for this task is unavailable — try "run diagnostics"'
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
