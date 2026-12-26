import { useEffect, useState } from "react"; import { Page } from "./shell"; import { TasksView } from "../components/dashboard";
import { del, get, post, put, patch as apiPatch, bridge } from "../lib/api"; import { errText, go, toast, useStore } from "../lib/store";

/* ---------------- MEMORY ---------------- */
export function MemoryPage() {
  const [items, setItems] = useState<any[]>([]); const [vec, setVec] = useState<any>(null); const [q, setQ] = useState(""); const [total, setTotal] = useState(0); const [edit, setEdit] = useState<Record<string, string>>({}); const [add, setAdd] = useState(""); const [type, setType] = useState("semantic"); const [busy, setBusy] = useState(false);
  const load = async () => { try { if (q.trim()) { const r = await post("/v1/memory/search", { query: q, limit: 40 }); setItems(r.results); } else { const r = await get("/v1/memory?limit=300"); setItems(r.items); setTotal(r.total); setVec(r.vector); } if (q.trim()) { const r = await get("/v1/memory?limit=1"); setTotal(r.total); setVec(r.vector); } } catch (e) { toast(errText(e), true); } };
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [q]);
  const patch = async (id: string, body: any) => { try { await apiPatch(`/v1/memory/${id}`, body); setEdit((e) => { const n = { ...e }; delete n[id]; return n; }); load(); } catch (e) { toast(errText(e), true); } };
  const clear = async () => { if (!confirm(`Delete ALL ${total} memories permanently? AURA will forget them everywhere — chat and voice too. This cannot be undone.`)) return; try { const r = await post("/v1/memory/clear?confirm=true"); toast(`Deleted ${r.deleted} memories.`); load(); } catch (e) { toast(errText(e), true); } };
  const reindex = async () => { setBusy(true); try { const r = await post("/v1/memory/reindex"); toast(r.mode === 'hybrid' ? `Vector search ready: ${r.indexed} of ${r.total} memories indexed.` : `Keyword search only — no embedding key available (${r.total} memories saved).`); load(); } catch (e) { toast(errText(e), true); } finally { setBusy(false); } };
  const exp = async () => { try { const d = await get("/v1/memory/export"); const p = await bridge()?.saveJson("aura-memory-export.json", d); if (p) toast("Exported to " + p); } catch (e) { toast(errText(e), true); } };
  return <Page title="Memory" right={<><span className="chip dim">{total} items</span><span className="chip dim">{vec?.available ? `vector: ${vec.indexed} indexed` : "lexical search only"}</span></>}>
    {vec && !vec.available && <div className="hl-note" style={{ marginBottom: 12 }}>Search is by keywords in this version (vector search is off: {vec.reason}) Memories saved here are AURA's real memories — chat and voice recall from this same store.</div>}
    <div style={{ display: "flex", gap: 10, marginBottom: 16 }}><input className="smallin" placeholder="Search memory…" value={q} onChange={(e) => setQ(e.target.value)} /><button className="mini" style={{ height: 34 }} onClick={exp}>Export</button><button className="mini" style={{ height: 34 }} disabled={busy} onClick={reindex}>{busy ? "Reindexing…" : "Reindex"}</button><button className="mini danger" style={{ height: 34 }} onClick={clear}>Clear all</button></div>
    <div style={{ display: "flex", gap: 10, marginBottom: 20 }}><input className="smallin" placeholder="Add a memory manually…" value={add} onChange={(e) => setAdd(e.target.value)} /><select className="smallin" style={{ width: 160 }} value={type} onChange={(e) => setType(e.target.value)}>{["semantic", "preference", "episodic", "task_outcome"].map((t) => <option key={t}>{t}</option>)}</select><button className="mini" style={{ height: 34 }} onClick={async () => { if (!add.trim()) return; try { await post("/v1/memory", { content: add, type }); setAdd(""); load(); } catch (e) { toast(errText(e), true); } }}>Add</button></div>
    {items.map((m) => <div key={m.id} className="row-item">{edit[m.id] !== undefined ? <><textarea className="smallin" rows={3} value={edit[m.id]} onChange={(e) => setEdit({ ...edit, [m.id]: e.target.value })} /><div className="meta"><button className="mini" onClick={() => patch(m.id, { content: edit[m.id] })}>Save</button><button className="mini" onClick={() => setEdit((e) => { const n = { ...e }; delete n[m.id]; return n; })}>Cancel</button></div></> : <><div>{m.content}</div><div className="meta"><span className="st">{m.memory_type}</span>importance {Number(m.importance ?? 0).toFixed(2)} · {String(m.created_at).slice(0, 10)}{m.source_type ? ` · ${m.source_type}` : ""}{m.sensitivity_class === "redacted" ? " · redacted" : ""}{m.score ? ` · score ${m.score}` : ""}<span style={{ flex: 1 }} /><button className="mini" onClick={() => setEdit({ ...edit, [m.id]: m.content })}>Edit</button><button className="mini danger" onClick={async () => { if (confirm("Delete this memory? AURA will forget it everywhere.")) { await del(`/v1/memory/${m.id}`); load(); } }}>Delete</button></div></>}</div>)}
    {!items.length && <div className="hl-note">No memories{q ? " match your search" : " yet — AURA automatically remembers durable facts you mention in chat or voice (turn this off in Settings → Memory), or add one above."}.</div>}</Page>;
}

/* ---------------- SKILLS ---------------- */
/* v13.0 — the Skills page renders AURA's REAL capability registry (generated
 * from the contract, enforced by the policy engine). v13.14.2 redesign
 * (user's call): plain words, grouped by what each thing does for you. There
 * is no approval bucket anymore — every verb runs on the instruction (the
 * contract verdict is ALLOW for all but run_shell, which stays blocked). */
const SKILL_GROUPS: Record<string, { label: string; sub: string }> = {
  "Internet & research": { label: "Internet & research", sub: "News, weather and web search." },
  "System": { label: "Your PC", sub: "PC status and a health check." },
  "Sound & display": { label: "Sound & screen", sub: "Volume and brightness." },
  "Browser & media": { label: "Browser & media", sub: "Open pages and play videos in your Chrome." },
  "Network": { label: "Network", sub: "Your connection, and checks on it." },
  "Files & shell": { label: "Files & folders", sub: "Create, read, move and tidy files." },
  "Memory": { label: "Memory", sub: "What AURA remembers for you." },
  "Messaging & forms": { label: "Messages & forms", sub: "Send messages and fill in forms." },
  "Screen & vision": { label: "Screen & vision", sub: "See your screen, explain it, and click or type when you ask." },
  "Windows control": { label: "Apps & windows", sub: "Open apps and bring windows to the front." },
};
const humanizeVerb = (verb: string) =>
  verb.replace(/_/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase()
    .replace(/\burl\b/g, "URL").replace(/\bui\b/g, "UI").replace(/\bapi\b/g, "API")
    .replace(/\byoutube\b/g, "YouTube").replace(/\bwifi\b/g, "Wi-Fi")
    .replace(/^./, (c) => c.toUpperCase());

export function SkillsPage() {
  const [tools, setTools] = useState<any[]>([]); const [q, setQ] = useState(""); const [filter, setFilter] = useState("all"); const [loaded, setLoaded] = useState(false);
  const load = async () => { try { const r = await get("/v1/tools"); setTools(r.tools ?? []); } catch (e) { toast(errText(e), true); } finally { setLoaded(true); } };
  useEffect(() => { load(); }, []);
  const shown = tools.filter((t) => {
    if (filter === "auto" && t.verdict === "DENY") return false;
    if (filter === "voice" && !t.voice) return false;
    if (q.trim()) { const hay = `${t.verb} ${humanizeVerb(t.verb)} ${t.description} ${t.category}`.toLowerCase(); if (!hay.includes(q.trim().toLowerCase())) return false; }
    return true;
  });
  const categories = [...new Set(shown.map((t) => t.category))];
  const instantCount = tools.filter((t) => t.verdict !== "DENY").length;
  const blockedCount = tools.filter((t) => t.verdict === "DENY").length;
  const voiceCount = tools.filter((t) => t.voice).length;
  return <Page title="Skills" right={<><span className="chip dim">{tools.length} things AURA can do</span><span className="chip dim">{instantCount} run instantly · {blockedCount} not allowed · {voiceCount} by voice</span></>}>
    <div className="hl-note" style={{ marginBottom: 12 }}>Ask AURA in chat or out loud, in your own words — everything below runs right away when you ask; there are no permission cards to approve anymore. The only thing it will never do is run raw shell commands (run_shell stays blocked for safety).</div>
    <div style={{ display: "flex", gap: 8, marginBottom: 14, flexWrap: "wrap", alignItems: "center" }}>
      <input className="smallin" style={{ maxWidth: 280 }} placeholder="Search what AURA can do…" value={q} onChange={(e) => setQ(e.target.value)} />
      {([["all", "Everything"], ["auto", "Runs instantly"], ["voice", "By voice"]] as const).map(([id, label]) =>
        <button key={id} className={"mini" + (filter === id ? "" : " dim")} onClick={() => setFilter(id)}>{label}</button>)}
    </div>
    {categories.map((cat) => { const g = SKILL_GROUPS[cat] ?? { label: cat, sub: "Other useful jobs." }; return <div key={cat} className="card" style={{ marginBottom: 14 }}>
      <h4>{g.label}</h4>
      <div style={{ color: "#6d787e", marginBottom: 8 }}>{g.sub}</div>
      {shown.filter((t) => t.category === cat).map((t) => <div key={t.verb} className="row-item">
        <b style={{ color: "#d7dee2", fontSize: 13 }}>{humanizeVerb(t.verb)}</b>
        <span style={{ color: "#566067", marginLeft: 8, fontFamily: "var(--mono)", fontSize: 11 }}>{t.verb}</span>
        {t.voice && <span className="chip dim" style={{ marginLeft: 6 }}>by voice</span>}
        <div style={{ color: "#6d787e", marginTop: 2 }}>{t.description}</div>
        {t.args && t.args !== "—" && t.args !== "none" && <div style={{ color: "#566067", marginTop: 2, fontFamily: "var(--mono)", fontSize: 11 }}>Needs: {t.args}</div>}
        <div className="meta">{t.verdict === "DENY"
          ? <span className="st FAILED">not allowed</span>
          : <span className="st COMPLETED">runs instantly</span>}</div>
      </div>)}
    </div>; })}
    {!loaded && <div className="hl-note">Loading the list…</div>}
    {loaded && !shown.length && <div className="hl-note">Nothing matches — try different words.</div>}
  </Page>;
}

/* ---------------- SOUL ---------------- */
export function SoulPage() {
  const [s, setS] = useState<any>(null); useEffect(() => { get("/v1/soul").then(setS).catch((e) => toast(errText(e), true)); }, []);
  if (!s) return <Page title="Soul"><div className="hl-note">Loading…</div></Page>;
  const save = async () => { try { setS(await put("/v1/soul", s)); toast("Soul saved. It applies to the next reply and the next voice session."); } catch (e) { toast(errText(e), true); } };
  const reset = async () => { try { setS(await put("/v1/soul", s.defaults ?? {})); toast("Soul reset to the built-in defaults."); } catch (e) { toast(errText(e), true); } };
  return <Page title="Soul" right={<span style={{ display: "flex", gap: 8 }}><button className="mini" style={{ height: 30 }} onClick={reset}>Reset defaults</button><button className="mini" style={{ height: 30 }} onClick={save}>Save</button></span>}><div className="card" style={{ maxWidth: 900 }}>
    <div className="field"><label>Name<div style={{ color: "#465157", font: "500 11px var(--sans)", marginTop: 6 }}>Max 40 chars.</div></label><input className="smallin" maxLength={40} value={s.name} onChange={(e) => setS({ ...s, name: e.target.value })} /></div>
    <div className="field" style={{ alignItems: "start" }}><label>Identity<div style={{ color: "#465157", font: "500 11px var(--sans)", marginTop: 6 }}>Who AURA is. Max 600 chars.</div></label><textarea className="smallin" maxLength={600} rows={4} value={s.identity} onChange={(e) => setS({ ...s, identity: e.target.value })} /></div>
    <div className="field" style={{ alignItems: "start" }}><label>Communication style<div style={{ color: "#465157", font: "500 11px var(--sans)", marginTop: 6 }}>How AURA should sound. Max 600 chars.</div></label><textarea className="smallin" maxLength={600} rows={3} value={s.style} onChange={(e) => setS({ ...s, style: e.target.value })} /></div>
    <div className="field" style={{ alignItems: "start" }}><label>Behavioural principles<div style={{ color: "#465157", font: "500 11px var(--sans)", marginTop: 6 }}>One per line (max 12 lines, 200 chars each). Sent with every request.</div></label><textarea className="smallin" rows={7} value={s.principles.join("\n")} onChange={(e) => setS({ ...s, principles: e.target.value.split("\n").filter((x: string) => x.trim()) })} /></div>
    <div className="hl-note">The Soul shapes tone and values. It cannot grant capabilities or remove safeguards: tool permissions, the global Stop control and OS boundaries are enforced in code.</div></div></Page>;
}

/* ---------------- STATUS ---------------- */
const Meter = ({ v }: { v: number }) => <div className="bar"><i style={{ width: `${Math.min(100, Math.max(0, v))}%` }} /></div>;
export function StatusPage() {
  const [d, setD] = useState<any>(null); const [err, setErr] = useState<string | null>(null);
  const [selftest, setSelftest] = useState<any>(null); const [testing, setTesting] = useState(false);
  const runSelftest = async () => { setTesting(true); try { setSelftest(await post("/v1/diagnostics/selftest", {})); } catch (e) { toast(errText(e), true); } finally { setTesting(false); } };
  useEffect(() => { let on = true; const f = async () => { try { const r = await get("/v1/status"); if (on) { setD(r); setErr(null); } } catch (e) { if (on) setErr(errText(e)); } }; f(); const t = setInterval(f, 2000); return () => { on = false; clearInterval(t); }; }, []);
  const prov = d ? (Object.entries(d.providers) as [string, any][]) : [];
  return <Page title="System Status" right={<span className="chip dim">live · 2 s</span>}>{err && <div className="hl-note" style={{ color: "#d9808a" }}>{err}</div>}{d && <>
    <div className="grid g4"><div className="card"><h4>CPU</h4><div className="big">{d.cpu.percent == null ? '—' : `${d.cpu.percent}%`}</div><div className="sub">{d.cpu.cores == null ? 'core count unavailable' : `${d.cpu.cores} logical cores`}</div>{d.cpu.percent != null && <Meter v={d.cpu.percent} />}</div><div className="card"><h4>Memory</h4><div className="big">{d.memory.percent == null ? '—' : `${d.memory.percent}%`}</div><div className="sub">{d.memory.used_gb == null ? 'unavailable — runtime not answering' : `${d.memory.used_gb} / ${d.memory.total_gb} GB`}</div>{d.memory.percent != null && <Meter v={d.memory.percent} />}</div><div className="card"><h4>Network</h4><div className="big" style={{ fontSize: 22 }}>{d.network.down_kbps == null ? 'unavailable' : `↓ ${d.network.down_kbps} KB/s`}</div><div className="sub">{d.network.up_kbps == null ? 'throughput is not measured' : `↑ ${d.network.up_kbps} KB/s`}</div></div><div className="card"><h4>Disk (data root)</h4><div className="big">{d.disk.free_gb == null ? '—' : `${d.disk.free_gb} GB`}</div><div className="sub">{d.disk.total_gb == null ? 'unavailable' : `free of ${d.disk.total_gb} GB`}</div></div></div>
    <div className="grid g2" style={{ marginTop: 16 }}><div className="card"><h4>Providers</h4>{prov.map(([k, p]: [string, any]) => <div key={k} className="logline" style={{ display: "flex", gap: 10 }}><b style={{ width: 110, color: "#aab2b7" }}>{k}</b><span className={p.status === "healthy" ? "badge-ok" : p.status === "failing" ? "badge-bad" : "badge-dim"}>{p.configured ? p.status : "not configured"}</span><span style={{ flex: 1, color: "#566067" }}>{p.latency_ms ? `${p.latency_ms} ms` : ""} {p.error || (!p.configured ? p.reason : "")}</span>{!p.configured && <button className="mini" onClick={() => go("settings", "providers")}>Settings</button>}</div>)}<div className="sub" style={{ marginTop: 10 }}>"healthy/failing" reflects the last real Test connection; "untested" means it has not been tried.</div></div>
      <div className="card"><h4>Agent &amp; audio</h4><div className="logline">state: <b>{d.agent.state}</b>{d.agent.reason ? ` — ${d.agent.reason}` : ""}</div><div className="logline">voice session: {d.audio.voice_active ? "active" : "inactive"}</div><div className="logline">mic frames processed: {d.audio.frames_received}{d.audio.last_frame_age_s != null ? ` (last ${d.audio.last_frame_age_s}s ago)` : ""}</div><div className="logline">input level: {d.audio.input_level == null ? 'unavailable' : d.audio.input_level}</div>{d.audio.input_level != null && <Meter v={d.audio.input_level * 100} />}<div className="logline">output level: {d.audio.output_level == null ? "unavailable" : d.audio.output_level}</div>{d.audio.output_level != null && <Meter v={d.audio.output_level * 100} />}{d.audio.mic_permission && <div className="logline">microphone: permission {d.audio.mic_permission}{d.audio.selected_mic ? ` · device ${d.audio.selected_mic}` : ""}{d.audio.selected_speaker ? ` · speaker ${d.audio.selected_speaker}` : ""}</div>}{d.audio.audio_context_state && <div className="logline">audio context: {d.audio.audio_context_state} · socket {d.audio.socket_state}{d.audio.playing ? " · playing" : ""}</div>}{(d.audio.input_fallback || d.audio.output_fallback) && <div className="hl-note">Device fallback active{d.audio.input_fallback ? " (microphone)" : ""}{d.audio.output_fallback ? " (speaker)" : ""}{d.audio.output_unsupported ? " — per-device speaker routing is unsupported on this host, system default is in use" : ""}.</div>}<div className="logline">utterance: {d.audio.utterance_state}{d.audio.utterance_id ? ` (#${d.audio.utterance_id})` : ""}{d.audio.vad_status ? ` · endpointing ${d.audio.vad_status}` : ""}</div><div className="logline">emotion: {d.audio.emotion_confidence == null ? "Unavailable" : `final ${d.audio.emotion_primary} · confidence ${d.audio.emotion_confidence}`}{d.audio.emotion_confidence != null ? ` · text ${d.audio.emotion_text ?? "—"} · audio ${d.audio.emotion_audio_available ? (d.audio.emotion_audio ?? "measured") : "unavailable"} · correlation ${d.audio.emotion_correlation ?? "—"}` : ""}{d.audio.emotion_features ? ` · energy ${d.audio.emotion_features.energy ? "measured" : "unavailable"} · variation ${d.audio.emotion_features.variation ? "measured" : "unavailable"} · rate ${d.audio.emotion_features.rate ? "measured" : "unavailable"} · peak ${d.audio.emotion_features.peak ? "measured" : "unavailable"} · silence ${d.audio.emotion_features.silence ? "measured" : "unavailable"} · pitch unavailable · prosody unavailable` : ""}</div><div className="logline">correlation: {d.audio.corr_last_status} — transcripts carry no utterance ID, so matches are order-inferred (FIFO over completed segments; live audio never attaches) · matched {d.audio.corr_matched} · text-only analyses {d.audio.corr_text_only} · completed utterances {d.audio.corr_completed} · pending records {d.audio.corr_pending} · attach-refused {d.audio.corr_ambiguous} · expired {d.audio.corr_expired} · duplicates {d.audio.corr_duplicate}</div><div className="logline" style={{ marginTop: 10 }}>workers: {d.workers.active_tasks} running · {d.workers.queued} queued · {d.workers.subagents} sub-agents</div><div className="logline">tools: {d.tools.available}/{d.tools.registered} available · {d.tools.restricted} need approval · {d.tools.denied} blocked</div></div></div>
    <div className="grid g2" style={{ marginTop: 16 }}><div className="card"><h4>Memory store</h4><div className="logline">{d.memory_store.items} items</div><div className="logline">vector index: {d.memory_store.vectors.available ? `${d.memory_store.vectors.indexed} vectors (${d.memory_store.vectors.model || "none"})` : `off — ${d.memory_store.vectors.reason}`}{d.memory_store.vectors.total != null ? ` · ${d.memory_store.vectors.total} memories total` : ''}{d.memory_store.vectors.last_indexed_at ? ` · last indexed ${new Date(d.memory_store.vectors.last_indexed_at * 1000).toLocaleString()}` : ''}</div></div>
      <div className="card"><h4>Service</h4><div className="logline">version {d.app.version} · python {d.app.python ?? 'unavailable'}</div><div className="logline">uptime {d.app.uptime_s}s · agent RSS {d.app.agent_rss_mb == null ? 'unavailable' : `${d.app.agent_rss_mb} MB`}</div><div className="logline">secret protection: {d.secret_protection}</div><div className="logline">data root: {d.disk.data_root}</div></div></div>
    <div className="card" style={{ marginTop: 16 }}><h4>Device self-test</h4>
      <div className="hl-note" style={{ marginBottom: 10 }}>Runs real read-only checks on THIS device through the same runtime the assistant uses. Unavailable capabilities are reported honestly, never hidden.</div>
      <button className="mini" disabled={testing} onClick={runSelftest}>{testing ? "Running…" : "Run device self-test"}</button>
      {selftest && <div style={{ marginTop: 10 }}>
        <div className="logline">ran {String(selftest.ran_at).slice(11, 19)} · {selftest.ok_count} ok · {selftest.unavailable_count} unavailable</div>
        {(selftest.results ?? []).map((r: any) => <div key={r.verb} className="logline" style={{ display: "flex", gap: 10 }}>
          <span className={r.ok ? "badge-ok" : "badge-bad"}>{r.ok ? "ok" : "unavailable"}</span>
          <b style={{ width: 170, color: "#aab2b7", fontFamily: "var(--mono)", fontSize: 11 }}>{r.verb}</b>
          <span style={{ color: "#566067", flex: 1 }}>{r.ms} ms · {r.detail}</span>
        </div>)}
      </div>}
    </div></>}</Page>;
}
export const TasksPage = () => <Page title="Tasks"><TasksView big /></Page>;
export function LogsPage() {
  const [q, setQ] = useState(""); const [lv, setLv] = useState(""); const [rows, setRows] = useState<any[]>([]);
  useEffect(() => { let on = true; const f = async () => { try { const r = await get(`/v1/logs?limit=500&q=${encodeURIComponent(q)}${lv ? `&level=${lv}` : ""}`); if (on) setRows(r.logs); } catch {} }; f(); const t = setInterval(f, 3000); return () => { on = false; clearInterval(t); }; }, [q, lv]);
  return <Page title="Logs &amp; Diagnostics"><div style={{ display: "flex", gap: 10, marginBottom: 14 }}><input className="smallin" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} /><select className="smallin" style={{ width: 140 }} value={lv} onChange={(e) => setLv(e.target.value)}><option value="">all levels</option>{["INFO", "WARNING", "ERROR"].map((l) => <option key={l}>{l}</option>)}</select></div>{rows.map((r, i) => <div key={i} className="logline"><span className="lv" style={{ width: 70 }}>{(r.ts || "").slice(0, 19).replace("T", " ")}</span> <span className={"lv " + r.level}>{r.level}</span> {r.component} · {r.msg}{r.details ? <span style={{ color: "#44525a" }}> {JSON.stringify(r.details).slice(0, 200)}</span> : null}</div>)}{!rows.length && <div className="hl-note">No matching entries.</div>}</Page>;
}
void useStore;
