import { useEffect, useMemo, useState } from "react"; import { Page, Toggle } from "./shell";
import { bridge, del, get, post, put } from "../lib/api"; import { errText, go, loadSettings, saveSettings, toast, useStore } from "../lib/store"; import { setEmotionFlagLocal } from "../lib/emotionVoice";

const SECTIONS = [
  { id: "providers", label: "Providers", kw: "nemotron sub-agent model gemini groq openrouter live tavily research internet search api key model endpoint credential test connection" },
  { id: "voice", label: "Voice", kw: "voice enable microphone input output device vad sensitivity interruption barge-in audio" },
  { id: "emotion", label: "Emotion & empathy", kw: "emotion empathy mood feelings tone sad happy frustrated worried confused calm voice personality delivery" },
  { id: "memory", label: "Memory", kw: "memory retention automatic sensitive export reindex delete categories" },
  { id: "pc-control", label: "PC control", kw: "computer use screen observation overlay outline cursor pill monitor emergency stop shortcut" },
  { id: "agent", label: "Agent limits", kw: "concurrency replans limits subagents tasks" },
  { id: "startup", label: "Startup", kw: "launch login start agent on launch" },
  { id: "interface", label: "Interface", kw: "reduced motion animation auto-connect" },
  { id: "storage", label: "Storage & privacy", kw: "data folder path local privacy data flow secrets dpapi" },
  { id: "diagnostics", label: "Diagnostics", kw: "logs diagnostics export system status redacted" },
  { id: "about", label: "About & updates", kw: "version build update license notices third party" },
];
function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) { return <div className="field"><label>{label}</label><div>{children}</div>{hint && <div className="hint">{hint}</div>}</div>; }
function useSet() { const s = useStore((x) => x.settings); return s; }

function Secret({ provider, label }: { provider: string; label: string }) {
  const sec = useStore((s) => s.secrets[provider]); const [v, setV] = useState(""); const [show, setShow] = useState(false);
  const save = async () => { try { const r = await put(`/v1/secrets/${provider}`, { value: v }); setV(""); toast(`${label} saved (${r.masked}).`); const st = await get("/v1/settings"); (await import("../lib/store")).store.set({ secrets: st.secrets }); } catch (e) { toast(errText(e), true); } };
  const rm = async () => { if (!confirm(`Delete the stored ${label}?`)) return; await del(`/v1/secrets/${provider}`); const st = await get("/v1/settings"); (await import("../lib/store")).store.set({ secrets: st.secrets }); };
  return <Field label={label} hint={sec?.set ? `Stored encrypted (${sec.masked}). Enter a new value to replace it.` : "Not set. Stored in the OS credential store (Windows Credential Manager); never written to config files or logs."}><div style={{ display: "flex", gap: 8 }}><input className="smallin" type={show ? "text" : "password"} autoComplete="off" spellCheck={false} placeholder={sec?.set ? sec.masked || "••••••••" : "paste API key"} value={v} onChange={(e) => setV(e.target.value)} /><button className="mini" onClick={() => setShow((x) => !x)}>{show ? "Hide" : "Show"}</button><button className="mini" disabled={!v} onClick={save}>Save</button>{sec?.set && <button className="mini danger" onClick={rm}>Delete</button>}</div></Field>;
}
function TestBtn({ id, before, onPick }: { id: string; before?: () => Promise<boolean>; onPick?: (m: string) => void }) {
  const [r, setR] = useState<any>(null); const [busy, setBusy] = useState(false);
  const run = async () => { setBusy(true); try { if (before && !(await before())) return; setR(await post(`/v1/providers/${id}/test`)); } catch (e) { setR({ ok: false, error: errText(e) }); } finally { setBusy(false); } };
  return <div style={{ margin: "4px 0 22px 248px" }}><div style={{ display: "flex", gap: 12, alignItems: "center" }}><button className="mini" style={{ height: 30 }} disabled={busy} onClick={run}>{busy ? "Testing…" : "Test connection"}</button>{r && <span className={r.ok ? "badge-ok" : "badge-bad"} style={{ font: "500 12px var(--sans)" }}>{r.ok ? `OK${r.latency_ms ? ` · ${r.latency_ms} ms` : ""}${r.detail ? ` · ${r.detail}` : ""}` : `Failed: ${r.error}`}</span>}</div>
    {r?.ok && r?.warning && <div className="testwarn" role="status">⚠ {r.warning}</div>}
    {r?.live_models && onPick && (r.live_models.length ? <div style={{ marginTop: 10 }}><div style={{ color: "#566067", font: "600 11px var(--sans)", marginBottom: 6 }}>Models your key can use — click to select:</div><div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>{r.live_models.map((m: string) => <button key={m} className="mini" onClick={() => { onPick(m); }}>{m}</button>)}</div></div> : r.models_error ? null : <div className="hl-note">The provider lists no models for this key.</div>)}</div>;
}
function Providers() {
  const s = useSet(); const [d, setD] = useState<any>(null); useEffect(() => { if (s) setD(JSON.parse(JSON.stringify(s.providers))); }, [s]);
  if (!d) return null; if (!d.groq) d.groq = { endpoint: "https://api.groq.com/openai/v1", modelId: "" }; if (!d.openrouter) d.openrouter = { endpoint: "https://openrouter.ai/api/v1", modelId: "" }; const up = (k: string, f: string, v: any) => setD({ ...d, [k]: { ...d[k], [f]: v } });
  const save = async () => { if (await saveSettings({ providers: d })) toast("Provider settings saved."); };
  const saveQuiet = () => saveSettings({ providers: d });
  const pickNem = async (m: string) => { up("nemotron", "modelId", m); if (await saveSettings({ providers: { nemotron: { modelId: m } } })) toast(`Model set to ${m}. Click Test connection again.`); };
  const pickLive = async (m: string) => { up("geminiLive", "modelId", m); if (await saveSettings({ providers: { geminiLive: { modelId: m } } })) toast(`Live model set to ${m}. Click Test connection again.`); };
  const pickGroq = async (m: string) => { up("groq", "modelId", m); if (await saveSettings({ providers: { groq: { modelId: m } } })) toast(`Model set to ${m}. Click Test connection again.`); };
  const pickOpen = async (m: string) => { up("openrouter", "modelId", m); if (await saveSettings({ providers: { openrouter: { modelId: m } } })) toast(`Model set to ${m}. Click Test connection again.`); };
  return <><div className="card" style={{ marginBottom: 18 }}><h4>Gemini — reasoning brain</h4>
    <Field label="Endpoint (OpenAI-compatible base URL)"><input className="smallin" value={d.nemotron.endpoint} onChange={(e) => up("nemotron", "endpoint", e.target.value)} /></Field>
    <Field label="Model ID" hint="This is the main brain. For Google's endpoint (the default above): click Test connection, then pick gemini-3.5-flash-lite from your list — it is fast, proven on your key, and it can see images. Only pick a model YOUR list shows."><input className="smallin" value={d.nemotron.modelId} placeholder="e.g. gemini-3.5-flash-lite" onChange={(e) => up("nemotron", "modelId", e.target.value)} /></Field>
    <Secret provider="nemotron" label="API key" />
    <Field label="Timeout (s)" hint="How long to wait for the model's answer. On a slow network keep at least 60 — AURA safely uses 60 even if you enter less (max 180)."><input className="smallin" type="number" min={1} max={180} value={d.nemotron.timeoutSeconds} onChange={(e) => up("nemotron", "timeoutSeconds", +e.target.value)} /></Field>
    <div style={{ color: "#465157", font: "500 11px var(--sans)", marginTop: -6, marginBottom: 14 }}>In effect: {Math.min(180, Math.max(60, Number(d.nemotron.timeoutSeconds) || 60))} seconds</div>
    <Field label="Sub-agent model ID (optional)" hint="Used for delegated sub-agents. Leave empty to work without sub-agents. Test connection lists the models your key can use."><input className="smallin" value={d.nemotron.subModelId} onChange={(e) => up("nemotron", "subModelId", e.target.value)} /></Field><TestBtn id="nemotron" before={saveQuiet} onPick={pickNem} /></div>
    <div className="card" style={{ marginBottom: 18 }}><h4>Groq — fast reasoning</h4>
      <Field label="Endpoint (OpenAI-compatible base URL)"><input className="smallin" value={d.groq.endpoint} onChange={(e) => up("groq", "endpoint", e.target.value)} /></Field>
      <Field label="Model ID" hint="Click Test connection — Groq lists the models your key can use and lets you pick one. For AURA pick a general chat model: llama-3.3-70b-versatile if it is in your list, otherwise the biggest llama chat model. Skip whisper/audio and guard models — AURA needs a chat model."><input className="smallin" value={d.groq.modelId} placeholder="e.g. llama-3.3-70b-versatile" onChange={(e) => up("groq", "modelId", e.target.value)} /></Field>
      <Secret provider="groq" label="API key" />
      <TestBtn id="groq" before={saveQuiet} onPick={pickGroq} /></div>
    <div className="card" style={{ marginBottom: 18 }}><h4>OpenRouter — free &amp; many models</h4>
      <Field label="Endpoint (OpenAI-compatible base URL)"><input className="smallin" value={d.openrouter.endpoint} onChange={(e) => up("openrouter", "endpoint", e.target.value)} /></Field>
      <Field label="Model ID" hint="Optional for AURA — leave this empty and openrouter/auto is used (chat backup and internet search both work that way). If you want to pick one: free models are listed first and end in :free — those cost nothing."><input className="smallin" value={d.openrouter.modelId} placeholder="optional — empty uses openrouter/auto" onChange={(e) => up("openrouter", "modelId", e.target.value)} /></Field>
      <Secret provider="openrouter" label="API key" />
      <TestBtn id="openrouter" before={saveQuiet} onPick={pickOpen} /></div>
    <div className="card" style={{ marginBottom: 18 }}><h4>Gemini Live — voice</h4>
      <Field label="Live model ID" hint="Default: models/gemini-3.8-live. Click Test connection — AURA asks Google which Live models your key can use and lets you pick one. If unsure, keep the default."><input className="smallin" value={d.geminiLive.modelId} onChange={(e) => up("geminiLive", "modelId", e.target.value)} /></Field>
      <Secret provider="geminiLive" label="API key" /><Field label="Voice" hint="Prebuilt Gemini Live voice. Default: Kore (warm, natural). Applies the next time you press START AI."><input className="smallin" value={d.geminiLive.voice} onChange={(e) => up("geminiLive", "voice", e.target.value)} /></Field><TestBtn id="geminiLive" before={saveQuiet} onPick={pickLive} /></div>
    <div className="card" style={{ marginBottom: 18 }}><h4>Internet research — OpenRouter</h4>
      <div className="hint" style={{ marginBottom: 12 }}>Internet research runs through OpenRouter — the key from the OpenRouter card above is used here. No separate Tavily key is needed.</div>
      <Field label="Max results" hint="Maximum results per search (1–20). Your configured Timeout (60–180 seconds) applies on slow networks too."><input className="smallin" type="number" min={1} max={20} value={d.research?.maxResults ?? 8} onChange={(e) => up("research", "maxResults", +e.target.value)} /></Field>
      <TestBtn id="research" before={saveQuiet} /></div>
    <button className="mini" style={{ height: 34, padding: "0 22px" }} onClick={save}>Save provider settings</button></>;
}
function Voice() {
  const s = useSet(); const [dev, setDev] = useState<any>(null); const [devNonce, setDevNonce] = useState(0); const agent = useStore((x) => x.agent); useEffect(() => { get("/v1/audio/devices").then(setDev).catch((e) => setDev({ available: false, reason: errText(e), inputs: [] })); }, [devNonce]); if (!s) return null; const g = s.providers.geminiLive;
  return <div className="card"><h4>Voice</h4>{dev && !dev.available && <div className="hl-note">Audio devices unavailable: {dev.reason}</div>}
    <Field label="Enable voice" hint="Off: START AI will not open the microphone (typing still works). On: voice needs a Live model + API key (Providers)."><Toggle on={s.voice.enabled} label="Voice" set={(v) => saveSettings({ voice: { enabled: v } })} /></Field>
    <Field label="Input device" hint="The mic AURA listens through. Applies the next START AI; if it was unplugged, AURA falls back to the system default and tells you."><select className="smallin" value={g.inputDeviceId ?? ""} onChange={(e) => saveSettings({ providers: { geminiLive: { inputDeviceId: e.target.value || null } } })}><option value="">System default</option>{dev?.inputs.map((d: any) => <option key={d.id} value={d.id}>{d.name}</option>)}</select><button className="mini" onClick={() => setDevNonce((n) => n + 1)}>Refresh devices</button></Field>
    <Field label="Output device" hint="Where AURA's voice plays. Same next-START rule; hosts without a per-device output sink keep the system default."><select className="smallin" value={g.outputDeviceId ?? ""} onChange={(e) => saveSettings({ providers: { geminiLive: { outputDeviceId: e.target.value || null } } })}><option value="">System default</option>{dev?.outputs.map((d: any) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
    <Field label="Voice activity sensitivity" hint="How readily AURA hears you start and stop speaking. High reacts to quieter speech; Low ignores room noise more."><select className="smallin" value={g.vadSensitivity} onChange={(e) => saveSettings({ providers: { geminiLive: { vadSensitivity: e.target.value } } })}><option>low</option><option>medium</option><option>high</option></select></Field>
    <Field label="Allow interruption (barge-in)" hint="On: talk over AURA and it stops mid-sentence. Off: AURA finishes what it is saying first."><Toggle on={g.allowInterruption} label="Barge-in" set={(v) => saveSettings({ providers: { geminiLive: { allowInterruption: v } } })} /></Field>
    <div className="hl-note">Device and sensitivity changes apply the next time you press START AI. Live input level and frame counts are in System Status while the AI is running (currently {agent.state}).</div></div>;
}
const ENROLL_PHRASES = [
  "আমি আউরা ব্যবহার করি",
  "আমার কণ্ঠ শুধু আমার",
  "আজকের আবহাওয়া কেমন?",
  "আমি ভয়েস দিয়ে কথা বলছি",
  "This is my enrolled voice",
];
function floatToPcm16B64(samples: Float32Array): string {
  const pcm = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i++) { const s = samples[i] ?? 0; const v = Math.max(-1, Math.min(1, s)); pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff; }
  const bytes = new Uint8Array(pcm.buffer); let bin = "";
  for (let i = 0; i < bytes.length; i += 8192) bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(bin);
}
async function recordPhrasePcmB64(ms = 4000, deviceId: string | null = null): Promise<string> {
  // v13.26.44: enroll through the mic picked in Voice settings (exact
  // constraint, system-default fallback if it vanished) — the voiceprint
  // must be recorded through the same mic the speaker gate will hear.
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: deviceId ? { deviceId: { exact: deviceId } } : true });
  } catch (e) {
    if (!deviceId) throw e;
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  }
  try {
    const rec = new MediaRecorder(stream); const chunks: Blob[] = [];
    rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    const stopped = new Promise<void>((res) => { rec.onstop = () => res(); });
    rec.start(); await new Promise((r) => setTimeout(r, ms)); rec.stop(); await stopped;
    const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
    const ctx = new AudioContext({ sampleRate: 16000 });
    try { const decoded = await ctx.decodeAudioData(await blob.arrayBuffer()); return floatToPcm16B64(decoded.getChannelData(0)); }
    finally { void ctx.close(); }
  } finally { stream.getTracks().forEach((t) => t.stop()); }
}
function VoiceAuthCard() {
  const [st, setSt] = useState<any>(null); const [busy, setBusy] = useState(""); const [confirmDel, setConfirmDel] = useState(false);
  const micId = useStore((x) => x.settings?.providers?.geminiLive?.inputDeviceId ?? null) as string | null;
  const load = () => { post("/v1/voiceprint/profile", { action: "status" }).then(setSt).catch((e) => setSt({ error: errText(e) })); };
  useEffect(load, []);
  const enroll = async () => {
    try {
      const samples: string[] = [];
      for (const phrase of ENROLL_PHRASES) { setBusy(`Read aloud now: “${phrase}”`); samples.push(await recordPhrasePcmB64(4000, micId)); }
      setBusy("Saving your voiceprint on this PC…");
      const r = await post<any>("/v1/voiceprint/enroll", { samples });
      if (r?.ok) toast("Voice enrolled. From now on only your voice reaches AURA after START AI.");
      else if (r?.error === "MODEL_DOWNLOADING") toast("Voice model is downloading (~28 MB, internet required). Wait a minute, then press Enroll again.", true);
      else toast(r?.message || "Enrollment failed.", true);
    } catch (e) { toast(errText(e), true); }
    finally { setBusy(""); load(); }
  };
  const remove = async () => { try { await post("/v1/voiceprint/profile", { action: "delete" }); toast("Voiceprint deleted from this PC."); setConfirmDel(false); } catch (e) { toast(errText(e), true); } load(); };
  return <div className="card"><h4>Voice Authentication (owner only)</h4>
    <div className="hl-note" style={{ marginBottom: 12 }}>When enrolled, AURA answers only YOUR voice — other people, TV and recordings are ignored before anything is sent to Gemini. The voiceprint is a small embedding (never raw recordings), created and checked entirely on this PC and encrypted at rest. First enrollment downloads a ~28 MB voice model (internet needed once, then it works offline).</div>
    {st?.error ? <div className="hl-note">Voice profile unavailable: {st.error}</div>
      : st?.profile_corrupt ? <div className="hl-note">Your saved voiceprint is damaged and cannot be read — the speaker gate now fails CLOSED (no voice reaches AURA) until you re-enroll below, which replaces it.</div>
      : st?.enrolled ? <div className="hl-note">Enrolled on this PC ({st.samples} samples). The speaker gate is armed: press START AI and only your voice will be heard.</div>
      : <div className="hl-note">Not enrolled yet.{st?.model_downloading ? " Voice model downloading — press Enroll again in a minute." : ""}</div>}
    <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
      <button className="mini" disabled={!!busy} onClick={() => void enroll()}>{busy ? "Working…" : st?.enrolled ? "Re-enroll my voice" : "Enroll my voice"}</button>
      {st?.enrolled && (confirmDel ? <><span style={{ font: "500 12px var(--sans)" }}>Delete voiceprint?</span><button className="mini danger" onClick={() => void remove()}>Yes, delete</button><button className="mini" onClick={() => setConfirmDel(false)}>Keep</button></> : <button className="mini danger" onClick={() => setConfirmDel(true)}>Delete voiceprint</button>)}
      {busy && <span style={{ font: "500 12px var(--sans)" }}>{busy}</span>}
    </div></div>;
}
function MemorySet() {
  const s = useSet(); if (!s) return null; const m = s.memory;
  return <div className="card"><h4>Memory</h4><Field label="Automatic memory" hint="Capture durable facts from what you say in chat and voice (including outcomes you mention yourself)."><Toggle on={m.automatic} label="Automatic memory" set={(v) => saveSettings({ memory: { automatic: v } })} /></Field>
    <div className="hl-note" style={{ marginBottom: 10 }}>Anything that looks like a key, token, password or card number is never stored. Memory search blends keywords with vector similarity when an embedder is configured (SQLite-backed store).</div>
    <Field label="Retention (days)" hint="Empty = keep until deleted. Old memories are pruned when you save this and on every startup."><input className="smallin" type="number" min={1} value={m.retentionDays ?? ""} onChange={(e) => saveSettings({ memory: { retentionDays: e.target.value ? +e.target.value : null } })} /></Field>
    <Field label="Categories">{["semantic", "preference", "episodic", "task_outcome"].map((c) => <label key={c} style={{ marginRight: 16, color: "#8a969c", font: "500 12px var(--sans)" }}><input type="checkbox" checked={m.categories.includes(c)} onChange={(e) => saveSettings({ memory: { categories: e.target.checked ? [...m.categories, c] : m.categories.filter((x: string) => x !== c) } })} /> {c}</label>)}</Field>
    <button className="mini" onClick={() => go("memory")}>Open Memory page (search, edit, delete, export, reindex, clear)</button></div>;
}
function EmotionSet() {
  const [on, setOn] = useState(true);
  const [state, setState] = useState<any>(null); const [err, setErr] = useState("");
  useEffect(() => { post("/records/emotion/prefs", {}).then((r: any) => { if (r && typeof r.enabled === "boolean") setOn(r.enabled); }).catch((e) => setErr(`Couldn't read the emotion preference (${errText(e)}) — showing local defaults.`)); post("/records/emotion/state", { query: "voice" }).then((r: any) => setState(r?.state ?? null)).catch(() => {}); }, []);
  const set = async (v: boolean) => { setOn(v); setEmotionFlagLocal(v); try { await post("/records/emotion/prefs", { enabled: v }); toast(`Emotion awareness ${v ? "on" : "off"}.`); } catch (e) { toast(errText(e), true); } };
  return <div className="card"><h4>Emotion &amp; empathy</h4>{err && <div className="hl-note" style={{ marginBottom: 10 }}>{err}</div>}
    <div className="hl-note" style={{ marginBottom: 10 }}>AURA notices emotional <b>signals</b> in your own words (and, in voice, coarse mic energy) and softens its tone to match — comfort when you are sad, calm steps when something keeps failing, simple options when you are confused. A signal is <b>not</b> a diagnosis: when the evidence is thin it says nothing and just replies normally. Detected emotions are <b>never stored</b> — they live in memory for the moment and only a line in the runtime log records them. Turning this off stops all analysis immediately.</div>
    <Field label="Emotion awareness" hint="Applies to typed chat and voice. The Soul still sets AURA's personality; this only adjusts tone and pace."><Toggle on={on} label="Emotion awareness" set={set} /></Field>
    <Field label="Last voice reading" hint={state ? `Signal: ${state.primary} · confidence ${Math.round((state.confidence ?? 0) * 100)}% · via ${state.source ?? "text"}` : "No voice turn analyzed yet this session."}>{state ? <span style={{ color: "#8a969c" }}>{state.primary} ({Math.round((state.confidence ?? 0) * 100)}%)</span> : <span style={{ color: "#8a969c" }}>—</span>}</Field></div>;
}
function PcControl() {
  const s = useSet(); const sc = useStore((x) => x.shortcut); if (!s) return null; const c = s.computerUse; const T = (k: string, label: string, hint?: string) => <Field label={label} hint={hint}><Toggle on={c[k]} label={label} set={(v) => saveSettings({ computerUse: { [k]: v } })} /></Field>;
  return <div className="card"><h4>PC control &amp; overlays</h4>{T("enabled", "Enable PC control", "Lets AURA click, type and launch apps as your Windows user. It cannot bypass UAC or OS permissions.")}{T("screenObservation", "Screen observation", "Needed to take screenshots and to verify actions by observing the screen.")}{T("overlaysEnabled", "Show overlays while controlling the PC")}{T("screenOutlineEnabled", "Screen outline")}{T("activityPillEnabled", "Activity pill")}{T("customCursorEnabled", "Click marker")}
    <Field label="Monitor index" hint="0 = primary monitor."><input className="smallin" type="number" min={0} value={c.monitorIndex} onChange={(e) => saveSettings({ computerUse: { monitorIndex: +e.target.value } })} /></Field>
    <Field label="Emergency stop shortcut" hint={sc ? (sc.accelerator ? `Registered: ${sc.accelerator}` : `Could not register "${sc.requested}" (in use by another app). Choose another.`) : "Global shortcut — fires even when AURA is behind other apps, e.g. Ctrl+Alt+Shift+S. Pressing it stops voice instantly."}><input className="smallin" defaultValue={c.emergencyStopShortcut} onBlur={(e) => e.target.value !== c.emergencyStopShortcut && saveSettings({ computerUse: { emergencyStopShortcut: e.target.value } })} /></Field></div>;
}
function Limits() { const s = useSet(); if (!s) return null; const l = s.limits; const N = (k: string, label: string, hint: string) => <Field label={label} hint={hint}><input className="smallin" type="number" value={l[k]} onChange={(e) => saveSettings({ limits: { [k]: +e.target.value } })} /></Field>;
  return <div className="card"><h4>Agent limits</h4><div className="hl-note" style={{ marginBottom: 10 }}>Reliability guards against runaway work — not capability restrictions. Changes apply immediately.</div>{N("maxConcurrentTasks", "Concurrent tasks", "1–8 — how many chats / tool calls may run at the same time")}<Field label="Concurrent sub-agents" hint="1–8 — reserved: delegated sub-agents are not part of this build yet, so nothing uses this number today. It is saved for when they ship."><input className="smallin" type="number" value={l.maxConcurrentSubagents} disabled /></Field>{N("maxReplans", "Max replans per task", "0–6 — retries of a failed step across one task (0 = never retry)")}</div>; }
function Startup() { const s = useSet(); if (!s) return null; return <div className="card"><h4>Startup</h4><Field label="Launch at Windows login" hint="Off by default. AURA opens at Windows sign-in using its current app location — if you move or reinstall AURA, toggle it off and on again to refresh the path."><Toggle on={s.startup.launchAtLogin} label="Launch at login" set={(v) => saveSettings({ startup: { launchAtLogin: v } })} /></Field><Field label="Start the AI automatically on launch" hint="Off by default: AURA never starts listening unless you choose this."><Toggle on={s.startup.startAgentOnLaunch} label="Start agent on launch" set={(v) => saveSettings({ startup: { startAgentOnLaunch: v } })} /></Field></div>; }
function Iface() { const s = useSet(); if (!s) return null; const theme = s.ui.theme === "light" ? "light" : "dark"; return <div className="card"><h4>Interface</h4><Field label="Theme" hint="Dark is the original AURA look. Light switches every panel, page and the orb to a light appearance — the layout never changes."><div style={{ display: "flex", gap: 8 }}><button className={"mini" + (theme === "dark" ? " onseg" : "")} aria-pressed={theme === "dark"} onClick={() => saveSettings({ ui: { theme: "dark" } })}>Dark</button><button className={"mini" + (theme === "light" ? " onseg" : "")} aria-pressed={theme === "light"} onClick={() => saveSettings({ ui: { theme: "light" } })}>Light</button></div></Field><Field label="Reduce motion" hint="Orb stays still; animations are minimised."><Toggle on={s.ui.reducedMotion} label="Reduce motion" set={(v) => saveSettings({ ui: { reducedMotion: v } })} /></Field><Field label="Auto-connect on send" hint="Sending a message starts the AI if it is stopped."><Toggle on={s.ui.autoConnectOnSend} label="Auto-connect" set={(v) => saveSettings({ ui: { autoConnectOnSend: v } })} /></Field></div>; }
function Storage() { const root = useStore((s) => s.dataRoot), prot = useStore((s) => s.secretProtection);
  return <div className="card"><h4>Storage &amp; privacy</h4><Field label="Data folder (read-only)"><div style={{ display: "flex", gap: 8 }}><input className="smallin" readOnly value={root} /><button className="mini" onClick={() => bridge()?.openDataFolder()}>Open</button></div></Field><Field label="Secret protection"><span style={{ color: prot === "windows-credential-manager" || prot === "os-keyring" ? "#6fd1a0" : "#c9a46a" }}>{prot === "windows-credential-manager" ? "Windows Credential Manager (current user)" : prot === "os-keyring" ? "OS keyring (current user)" : `${prot} — keys are NOT saved between runs`}</span></Field>
    <div className="hl-note"><b>What leaves this PC:</b> Gemini (the chat brain) receives your prompts, retrieved memories and tool results; Gemini Live (voice) receives your microphone audio and its replies; your configured research provider (OpenRouter or Tavily) receives search queries. Everything else (memory, tasks, logs, skills, settings) stays under the data folder. Nothing syncs silently. Diagnostics exports are redacted by default.</div></div>; }
function Diag() { const [prev, setPrev] = useState<any>(null);
  return <div className="card"><h4>Diagnostics</h4><div style={{ display: "flex", gap: 10, marginBottom: 14 }}><button className="mini" onClick={() => go("status")}>System Status</button><button className="mini" onClick={() => go("logs")}>Logs</button><button className="mini" onClick={async () => { try { setPrev(await post("/v1/diagnostics/preview")); } catch (e) { toast(errText(e), true); } }}>Preview redacted export</button>{prev && <button className="mini" onClick={async () => { try { const r = await post("/v1/diagnostics/export"); toast("Saved to " + r.path); } catch (e) { toast(errText(e), true); } }}>Save export</button>}</div>{prev && <textarea className="smallin" rows={16} readOnly value={JSON.stringify(prev, null, 2)} />}</div>; }
function About() { const [i, setI] = useState<any>(null); useEffect(() => { bridge()?.info().then(setI); }, []);
  const openReleases = async () => { try { const ok = await bridge()?.openReleases(); if (!ok) toast("Could not open the releases page just now.", true); } catch (e) { toast(errText(e), true); } };
  return <div className="card"><h4>About &amp; updates</h4>{i ? <><div className="logline">AURA · v{i.version}</div><div className="logline">Installer file for this version: AURA_{i.version}_x64-setup.exe</div><div className="logline">Desktop host: {i.shell}</div><div className="logline">{i.packaged ? "installed build" : "development build"} · {i.platform}</div></> : <div className="hl-note">Desktop info unavailable.</div>}<div className="hl-note">Updates: automatic updating is not enabled in this build — install new versions with the installer from the <button className="mini" onClick={openReleases}>releases page</button>; your data folder is preserved and, before any database upgrade on first launch, a backup copy (aura.db.pre-v*.bak) is written beside the database so it can be rolled back by hand. Third-party notices ship with the installer as THIRD_PARTY_NOTICES.md; the privacy/data-flow summary ships as PRIVACY.md.</div></div>; }

export function SettingsPage() {
  const arg = useStore((s) => s.routeArg); const settingsError = useStore((s) => s.settingsError); const hasSettings = useStore((s) => s.settings !== null); const [sec, setSec] = useState(arg || "providers"); const [q, setQ] = useState(""); useEffect(() => { if (arg) setSec(arg); }, [arg]);
  const list = useMemo(() => { const t = q.trim().toLowerCase(); return t ? SECTIONS.filter((s) => (s.label + " " + s.kw).toLowerCase().includes(t)) : SECTIONS; }, [q]);
  const body = { providers: <Providers />, voice: <><Voice /><VoiceAuthCard /></>, emotion: <EmotionSet />, memory: <MemorySet />, "pc-control": <PcControl />, agent: <Limits />, startup: <Startup />, interface: <Iface />, storage: <Storage />, diagnostics: <Diag />, about: <About /> }[sec] ?? <Providers />;
  return <Page title="Settings"><div className="set-layout"><div className="set-nav"><input className="smallin" placeholder="Search settings…" value={q} onChange={(e) => setQ(e.target.value)} style={{ marginBottom: 12 }} />{list.map((s) => <button key={s.id} className={sec === s.id ? "on" : ""} onClick={() => setSec(s.id)}>{s.label}</button>)}{!list.length && <div className="hl-note">No matching settings.</div>}</div><div className="set-main">{settingsError && <div className="hl-note" style={{ marginBottom: 12 }}>Couldn't load settings ({settingsError}).{!hasSettings ? " Nothing on this page can load until this works." : ""} <button className="mini" onClick={() => void loadSettings()}>Retry</button></div>}{body}</div></div></Page>;
}
