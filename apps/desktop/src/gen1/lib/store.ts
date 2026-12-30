import { useSyncExternalStore } from "react";
import { ApiError, bridge, get, post, put } from "./api";

export type AgentState = "STOPPED" | "STARTING" | "LISTENING" | "READY" | "THINKING" | "SPEAKING" | "EXECUTING" | "RECONNECTING" | "DEGRADED" | "STOPPING" | "ERROR";
export interface AgentSnap { state: AgentState; reason: string | null; error: any; voice_active: boolean; can_start: boolean; can_stop: boolean; active_tasks: number }
export interface ChatMsg { id: string; role: "user" | "assistant" | "error"; content: string; streaming?: boolean; tools?: any[]; link?: string; voice?: boolean }
export interface State {
  service: { state: "starting" | "ready" | "crashed" | "stopped" | "unavailable"; detail: string | null };
  agent: AgentSnap; settings: any | null; secrets: Record<string, { set: boolean; masked: string | null }>; dataRoot: string; secretProtection: string;
  tasks: any[]; subagents: any[]; feed: { t: string; type: string; text: string }[]; visual: any | null; route: string; routeArg: string | null;
  conversationId: string | null; messages: ChatMsg[]; sending: boolean; toast: { text: string; err?: boolean; id: number } | null; chatDraft: string; voiceStreaming: boolean; shortcut: { accelerator: string | null; requested: string } | null; tab: "CHATS" | "LOGS" | "NOTES" | "TASKS"; confirm: { task_id: string; question: string; detail?: string | null } | null;
  // v13.26.44 — boot/poll failures are VISIBLE now (the `catch {}` era showed
  // stale-or-empty panels with no reason). Each clears on the next success.
  settingsError: string | null; tasksError: string | null; visualError: string | null;
}
const initial: State = { service: { state: "starting", detail: null }, agent: { state: "STOPPED", reason: null, error: null, voice_active: false, can_start: true, can_stop: false, active_tasks: 0 }, settings: null, secrets: {}, dataRoot: "", secretProtection: "",
  tasks: [], subagents: [], feed: [], visual: null, route: "home", routeArg: null, conversationId: null, messages: [], sending: false, toast: null, chatDraft: "", voiceStreaming: false, shortcut: null, tab: "CHATS", confirm: null, settingsError: null, tasksError: null, visualError: null };
let state = initial; const subs = new Set<() => void>();
export const store = { get: () => state, set(p: Partial<State> | ((s: State) => Partial<State>)) { state = { ...state, ...(typeof p === "function" ? p(state) : p) }; subs.forEach((f) => f()); }, subscribe: (f: () => void) => { subs.add(f); return () => subs.delete(f); } };
export function useStore<T>(sel: (s: State) => T): T { return useSyncExternalStore(store.subscribe, () => sel(store.get())); }

// high-frequency audio telemetry lives outside React state (read by the orb canvas each frame)
export const signal = { level: 0, dir: "in" as "in" | "out", at: 0 };

let toastId = 0;
export const toast = (text: string, err = false) => { const id = ++toastId; store.set({ toast: { text, err, id } }); setTimeout(() => { if (store.get().toast?.id === id) store.set({ toast: null }); }, err ? 7000 : 3500); };
export const go = (route: string, arg: string | null = null) => store.set({ route, routeArg: arg });
export const openSettingsLink = (link?: string) => go("settings", (link || "settings/providers").split("/")[1] || "providers");
export const errText = (e: unknown) => (e instanceof ApiError ? e.message + (e.hint && !e.message.includes(e.hint) ? ` — ${e.hint}` : "") : String((e as any)?.message || e));

let tTimer: any;
export const refreshTasks = () => { clearTimeout(tTimer); tTimer = setTimeout(async () => { try { const [t, s] = await Promise.all([get("/v1/tasks?limit=60"), get("/v1/subagents")]); store.set({ tasks: t.tasks, subagents: s.agents, tasksError: null }); } catch (e) { store.set({ tasksError: errText(e) }); } }, 150); };
/** v13.2 — appearance: 'dark' is the original STONIC look, 'light' is the
 *  light theme. One attribute on <html> drives every CSS override; applying it
 *  is instant and never touches the layout. */
export function applyTheme(theme: unknown): void {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.theme = theme === "light" ? "light" : "dark";
}
/** Apply the persisted theme before the first settings fetch so the app never
 *  flashes the wrong colour scheme on launch. */
export function initTheme(): void {
  try {
    const raw = JSON.parse(localStorage.getItem("aura.gen1.v1") ?? "{}");
    applyTheme(raw?.settings?.ui?.theme);
  } catch { applyTheme("dark"); }
}
export async function loadSettings() { try { const r = await get("/v1/settings"); store.set({ settings: r.settings, secrets: r.secrets, dataRoot: r.data_root, secretProtection: r.secret_protection, settingsError: null }); applyTheme(r.settings?.ui?.theme); } catch (e) { store.set({ settingsError: errText(e) }); } }
export async function saveSettings(patch: any) { try { const r = await put("/v1/settings", patch); store.set({ settings: r.settings }); applyTheme(r.settings?.ui?.theme); return true; } catch (e) { toast(errText(e), true); return false; } }
export async function loadVisual() { try { const r = await get("/v1/visual/latest"); if (r.visual) store.set({ visual: r.visual, visualError: null }); } catch (e) { store.set({ visualError: errText(e) }); } }

const FEED_SKIP = /^(voice\.level|chat\.delta|heartbeat|hello)$/;
function feedText(ev: any): string {
  const p = ev.payload || {}; switch (ev.type) {
    case "agent.state_changed": return `state ${p.from} → ${p.to}${p.reason ? ` (${String(p.reason).slice(0, 60)})` : ""}`;
    case "provider.health_changed": return `${p.provider} ${p.ok ? "healthy" : "failing"}`;
    case "task.created": return `task created: ${String(p.goal).slice(0, 50)}`; case "task.step_started": return `step: ${p.title}`;
    case "tool.started": case "tool.finished": return `${ev.type.split(".")[1]} ${p.tool}`; case "computer.action_started": return `pc: ${p.label}`;
    case "voice.transcript": return `${p.role}: ${String(p.text).slice(0, 60)}`; case "chat.message": return `${p.role}: ${String(p.text).slice(0, 60)}`; case "notice": return String(p.text ?? "").slice(0, 80); default: return JSON.stringify(p).slice(0, 80);
  }
}
let notesLoaded = false;
export function initBridge() {
  const b = bridge();
  if (!b) { store.set({ service: { state: "unavailable", detail: "Not running inside the Aura desktop shell." } }); return; }
  b.onService((s) => { const was = store.get().service.state; store.set({ service: { state: s.state, detail: s.detail } }); if (s.state === "ready") { bootData(); } else if (s.state === "crashed") store.set((st) => ({ agent: { ...st.agent, state: "STOPPED", can_start: false, can_stop: false, voice_active: false, reason: s.detail } })); void was; });
  b.onShortcut((s) => store.set({ shortcut: s })); b.onEmergencyStop(() => toast("Emergency stop triggered — AURA is stopping."));
  b.onEvent((ev) => {
    if (ev.type === "hello") { store.set({ agent: ev.state }); return; } if (ev.type === "heartbeat") return;
    if (ev.type === "voice.level") { signal.level = ev.payload.level; signal.dir = ev.payload.direction; signal.at = performance.now(); return; }
    if (ev.type === "agent.state_changed") store.set({ agent: { ...store.get().agent, state: ev.payload.to, reason: ev.payload.reason, error: ev.payload.error, voice_active: ev.payload.voice_active, can_start: ["STOPPED", "ERROR"].includes(ev.payload.to), can_stop: !["STOPPED", "STOPPING", "ERROR"].includes(ev.payload.to) } });
      // v13.9 field fix (user screenshot 2026-12-24: "review the Allow / Deny banner"
      // with NO banner on screen): the agent state above is the VOICE agent's — every
      // chat send auto-connects voice ("Auto-connect on send"), a failed Gemini Live
      // start lands in ERROR, and this line used to wipe the pending CHAT approval
      // banner at the same moment. A chat approval belongs to its task: it clears only
      // on task.completed / task.failed / task.cancelled (the line below) or when the
      // user answers it — never because a voice session changed state.
    if (ev.type === "chat.delta") { const { message_id, delta, conversation_id } = ev.payload; store.set((s) => { if (s.conversationId && conversation_id !== s.conversationId) return {}; const m = s.messages.slice(); const i = m.findIndex((x) => x.id === message_id); if (i >= 0 && m[i]) m[i] = { ...(m[i] as ChatMsg), content: (m[i] as ChatMsg).content + delta }; else m.push({ id: message_id, role: "assistant", content: delta, streaming: true }); return { messages: m }; }); return; }
    // v13.26.9 FIELD FIX: a reply heard via Live AND received via chat used to
    // render TWICE (identical bubbles back to back). The chat copy wins; this
    // turn's earlier voice copy (after the last user bubble) is dropped.
    if (ev.type === "chat.message_complete") { const p = ev.payload; store.set((s) => { if (s.conversationId && p.conversation_id !== s.conversationId) return {}; const lastUser = s.messages.reduce((acc, x, i) => (x.role === "user" ? i : acc), -1); const m = s.messages.filter((x, i) => x.id !== p.message_id && !(i > lastUser && x.role === "assistant" && x.voice && x.content.trim() === String(p.content || "").trim())); m.push({ id: p.message_id, role: "assistant", content: p.content, tools: p.tools }); return { messages: m }; }); return; }
    if (ev.type === "task.confirmation") store.set({ confirm: { task_id: ev.payload.task_id || ev.task_id, question: String(ev.payload.question || "Allow this action?"), detail: ev.payload.detail ? String(ev.payload.detail) : null } });
    if (/^task\.(completed|failed|cancelled)$/.test(ev.type) && store.get().confirm?.task_id === (ev.task_id || ev.payload?.task_id)) store.set({ confirm: null });
    if (ev.type.startsWith("task.")) refreshTasks(); if (ev.type === "settings.changed") loadSettings();
    if (ev.type === "visual.render") store.set({ visual: ev.payload });
    if (!FEED_SKIP.test(ev.type)) store.set((s) => ({ feed: [...s.feed.slice(-79), { t: String(ev.timestamp).slice(11, 19), type: ev.type, text: feedText(ev) }] }));
  });
  b.info().then((i) => { if (i?.service === "ready") bootData(); });
}
async function bootData() { await Promise.all([loadSettings(), loadVisual()]); refreshTasks(); try { store.set({ agent: await get("/v1/agent/state") }); } catch (e) { toast(`Could not read the agent state at startup (${errText(e)}).`, true); } void notesLoaded; }

export async function startAgent() { try { await post("/v1/agent/start"); } catch (e) { toast(errText(e), true); } }
export async function answerConfirm(approved: boolean) { const c = store.get().confirm; if (!c) return; store.set({ confirm: null }); try { await post(`/v1/tasks/${c.task_id}/confirm`, { approved }); } catch (e) { toast(errText(e), true); } }
export async function stopAgent() { try { await post("/v1/agent/stop"); } catch (e) { toast(errText(e), true); } }
export async function sendChat(text: string) {
  const s = store.get(); if (!text.trim() || s.sending) return;
  const um: ChatMsg = { id: "u" + Date.now(), role: "user", content: text }; store.set({ messages: [...s.messages, um], sending: true, chatDraft: "" });
  try { const r = await post("/v1/chat", { text, conversation_id: s.conversationId }); store.set((st) => { if (st.messages.some((m) => m.id === r.message_id)) return { conversationId: r.conversation_id, sending: false }; const lastUser = st.messages.reduce((acc, x, i) => (x.role === "user" ? i : acc), -1); const base = st.messages.filter((x, i) => !(i > lastUser && x.role === "assistant" && x.voice && x.content.trim() === String(r.content || "").trim())); return { conversationId: r.conversation_id, sending: false, messages: [...base, { id: r.message_id, role: "assistant", content: r.content, tools: r.tools }] }; }); refreshTasks(); }
  catch (e) { store.set((st) => ({ sending: false, messages: [...st.messages.filter((m) => !m.streaming), { id: "e" + Date.now(), role: "error", content: errText(e), link: e instanceof ApiError ? e.settingsLink : undefined }] })); }
}
/** v13.12 — the Transcript Manager's writes into the SAME messages array.
 *  `streamVoice` replaces the tail voice-assistant bubble (Live deltas are
 *  cumulative); `finalizeVoice` freezes it with exactly what was spoken. */
export function streamVoice(text: string): void {
  if (!text) return;
  store.set((s) => {
    const msgs = [...s.messages];
    let i = -1;
    for (let k = msgs.length - 1; k >= 0; k--) { const m = msgs[k]; if (m && m.role === "assistant" && m.voice) { i = k; break; } }
    const cur = i >= 0 ? msgs[i] : undefined;
    // v13.25.14 FIELD FIX: only replace the tail bubble while THIS turn is
    // still streaming (voiceStreaming). The old tail-search replaced the
    // PREVIOUS turn's finalized bubble too — so a whole session kept exactly
    // one assistant bubble (at the first turn's slot, scrolled off-screen)
    // and every later reply silently overwrote it. The user saw his own
    // bubbles arrive and never hers.
    if (cur && s.voiceStreaming) msgs[i] = { ...cur, content: text };
    else msgs.push({ id: "a" + Date.now(), role: "assistant", content: text, voice: true });
    return { messages: msgs, voiceStreaming: true };
  });
}
export function finalizeVoice(text: string, interrupted: boolean): void {
  void interrupted; // the bubble keeps the spoken text either way (spec: interruption keeps what was heard)
  store.set((s) => {
    let msgs = [...s.messages];
    // v13.26.9 FIELD FIX: the same reply rendered via chat AND via voice used
    // to show twice (identical bubbles, field 2026-12-27). Whichever renders
    // last drops this turn's earlier copy; bubbles before the last user
    // message (earlier turns, even identical) are never touched.
    const lastUser = msgs.reduce((acc, x, i) => (x.role === "user" ? i : acc), -1);
    if (text) msgs = msgs.filter((x, i) => !(i > lastUser && x.role === "assistant" && !x.voice && x.content.trim() === text.trim()));
    let i = -1;
    for (let k = msgs.length - 1; k >= 0; k--) { const m = msgs[k]; if (m && m.role === "assistant" && m.voice) { i = k; break; } }
    const cur = i >= 0 ? msgs[i] : undefined;
    // v13.25.14: same turn-scoping as streamVoice — a finalized bubble from
    // an earlier turn is never overwritten; a reply whose partials never
    // arrived pushes its own bubble instead.
    if (cur && s.voiceStreaming) msgs[i] = { ...cur, content: text || cur.content };
    else if (text) msgs.push({ id: "a" + Date.now(), role: "assistant", content: text, voice: true });
    return { messages: msgs, voiceStreaming: false };
  });
}
export const newChat = () => store.set({ conversationId: null, messages: [], sending: false, voiceStreaming: false });
export async function openConversation(id: string) { try { const r = await get(`/v1/conversations/${id}/messages`); store.set({ conversationId: id, messages: r.messages.map((m: any) => ({ id: m.id, role: m.role, content: m.content })), tab: "CHATS", voiceStreaming: false }); } catch (e) { toast(errText(e), true); } }
