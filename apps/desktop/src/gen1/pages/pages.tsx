import { Fragment, useEffect, useState } from "react"; import { Page } from "./shell"; import { TasksView } from "../components/dashboard";
import { del, get, post, put, patch as apiPatch, bridge } from "../lib/api";
import { Sparkles, Package, CheckCircle2, Search, LayoutGrid, Ban, GraduationCap, Clock, FileText, Table, FolderOpen, Image, Video, Music, MessageSquare, BookOpen, Terminal, Brain, Settings, Globe, Download, Trophy, Pause, Play, Upload, Store, RefreshCw, Volume2, Sun, CloudSun, Newspaper, Wifi, Camera, Eye, AppWindow, Mic, Zap, Wrench, Activity, Layers, User, Plus, Shield, EllipsisVertical, RotateCcw, ChevronDown, ChevronUp } from "lucide-react"; import { errText, go, toast, useStore } from "../lib/store";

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
/* v13.26.5 — full-page redesign: an icon for every tool group and verb,
 * so the built-in capability list reads as colorful cards, not raw rows. */
const CATEGORY_ICONS: Record<string, any> = {
  "Internet & research": Globe, "System": Activity, "Sound & display": Volume2,
  "Browser & media": Play, "Network": Wifi, "Files & shell": FolderOpen,
  "Memory": Brain, "Messaging & forms": MessageSquare,
  "Screen & vision": Eye, "Windows control": AppWindow,
};
function toolIcon(t: any) {
  const hay = `${t.verb} ${t.description ?? ""}`.toLowerCase();
  if (/volume|mute|sound/.test(hay)) return Volume2;
  if (/brightness|bright/.test(hay)) return Sun;
  if (/weather/.test(hay)) return CloudSun;
  if (/news/.test(hay)) return Newspaper;
  if (/wifi|wi-fi|network/.test(hay)) return Wifi;
  if (/screenshot|capture|record/.test(hay)) return Camera;
  if (/memory|remember|recall|forget/.test(hay)) return Brain;
  if (/message|contact|mail/.test(hay)) return MessageSquare;
  if (/folder|file|document|spreadsheet/.test(hay)) return FolderOpen;
  if (/window|app|focus|launch/.test(hay)) return AppWindow;
  if (/image|photo|vision|ocr|screen|click|type/.test(hay)) return Eye;
  if (/video|youtube|media|play/.test(hay)) return Play;
  if (/music|audio|radio/.test(hay)) return Music;
  if (/shell|terminal|command/.test(hay)) return Terminal;
  if (/reminder|calendar|clock|timer/.test(hay)) return Clock;
  return Wrench;
}
const humanizeVerb = (verb: string) =>
  verb.replace(/_/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase()
    .replace(/\burl\b/g, "URL").replace(/\bui\b/g, "UI").replace(/\bapi\b/g, "API")
    .replace(/\byoutube\b/g, "YouTube").replace(/\bwifi\b/g, "Wi-Fi")
    .replace(/^./, (c) => c.toUpperCase());

/* v13.26 — Dynamic Skill Engine library: real runtime skills (knowledge /
 * learned / executable). Imported skills are installed DISABLED; learned
 * drafts wait here for approval. The tools registry below stays the
 * built-in capability list these skills stand on. */
function fmtWhen(ts: any): string {
  if (!ts) return "never";
  try { return new Date(Number(ts) * 1000).toLocaleString(); } catch { return "never"; }
}
/* v13.26.2 — colorful-redesign helpers (user's reference picture): one
 * gradient theme per card, an icon by what the skill does, and a status
 * badge that says the one thing that matters first. */
const SK_THEMES = ["blue", "emerald", "amber", "rose", "violet", "cyan"];
function skillIcon(s: any) {
  const hay = `${s.name} ${s.id} ${s.description ?? ""}`.toLowerCase();
  if (/pdf/.test(hay)) return FileText;
  if (/youtube/.test(hay)) return Play;
  if (/excel|spreadsheet|sheet|csv|chart|analytics|data/.test(hay)) return Table;
  if (/folder|organizer|organiser|tidy|files?\b/.test(hay)) return FolderOpen;
  if (/image|photo|screenshot|vision|screen|ocr|logo|design|3d|art/.test(hay)) return Image;
  if (/video|movie|record|camera/.test(hay)) return Video;
  if (/music|audio|sound|volume/.test(hay)) return Music;
  if (/security|password|vault|shield|privacy/.test(hay)) return Shield;
  if (/code|coding|developer|program|debug|git\b/.test(hay)) return Terminal;
  if (/power|battery|energy/.test(hay)) return Zap;
  if (/message|mail|contact|chat/.test(hay)) return MessageSquare;
  if (/weather|news|web|search|browser|internet/.test(hay)) return Globe;
  if (/remind|calendar|schedule|clock|timer/.test(hay)) return Clock;
  if (/system|pc status|doctor|windows|info/.test(hay)) return Settings;
  if (s.type === "executable") return Terminal;
  if (s.type === "learned") return GraduationCap;
  if (s.type === "knowledge") return BookOpen;
  return Brain;
}
/* v13.26.11 — table helpers: status dot+label (reference), type labels, and a
 * stable category-pill hue so the same category always wears the same color. */
function skillStatusPill(s: any) {
  const st = s.status;
  if (st === "enabled") return <span className="sk-status on"><i />Active</span>;
  if (st === "disabled") return <span className="sk-status off"><i />Disabled</span>;
  if (st === "pending_approval") return <span className="sk-status pend"><i />Pending</span>;
  if (st === "error") return <span className="sk-status err"><i />Error</span>;
  if (st === "executing") return <span className="sk-status run"><i />Running</span>;
  return <span className="sk-status inst"><i />Installed</span>;
}
const SK_TYPE_LABEL: Record<string, string> = { knowledge: "Knowledge", learned: "Learned", executable: "Executable" };
function catPillClass(cat: string): string {
  let h = 0; for (const c of cat) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return "cat" + (h % 6);
}
function skillCategory(s: any): string {
  return s.manifest?.category || (s.type === "learned" ? "Learned" : s.source === "builtin" ? "Builtin" : "General");
}
function SkillLibrary() {
  const [skills, setSkills] = useState<any[]>([]); const [stats, setStats] = useState<any>(null);
  const [drafts, setDrafts] = useState<any[]>([]); const [err, setErr] = useState("");
  const [openId, setOpenId] = useState(""); const [detail, setDetail] = useState<any>(null);
  const [cfgText, setCfgText] = useState("{}"); const [tryGoal, setTryGoal] = useState("");
  const [impPath, setImpPath] = useState(""); const [preview, setPreview] = useState<any>(null);
  const [mktUrl, setMktUrl] = useState(""); const [mktEntries, setMktEntries] = useState<any[]>([]);
  const [syncPath, setSyncPath] = useState(""); const [syncMsg, setSyncMsg] = useState("");
  const [libFilter, setLibFilter] = useState("all"); const [libQuery, setLibQuery] = useState("");
  const [sortKey, setSortKey] = useState(""); const [sortDir, setSortDir] = useState(1);
  const [menuId, setMenuId] = useState("");
  const [libNoticeHidden, setLibNoticeHidden] = useState(() => { try { return localStorage.getItem("aura-lib-notice") === "1"; } catch { return false; } });
  const load = async () => {
    try { const r = await get("/v1/skills"); setSkills(r.skills ?? []); setStats(r.stats ?? null); setErr(""); }
    catch (e) { setErr("Skill engine is not answering right now — the tool list below still works."); }
    try { const d = await get("/v1/skills/pending"); setDrafts(d.drafts ?? []); } catch { /* pending list is best-effort */ }
  };
  useEffect(() => { load(); }, []);
  const act = async (path: string, body?: any, okMsg?: string) => {
    try { const r = await post(path, body ?? {}); if (okMsg) toast(okMsg); await load(); return r; }
    catch (e) { toast(errText(e), true); return null; }
  };
  const openDetail = async (id: string) => {
    if (openId === id) { setOpenId(""); setDetail(null); return; }
    setOpenId(id); setDetail(null); setTryGoal("");
    try { const d = await get(`/v1/skills/${id}`); setDetail(d); setCfgText(JSON.stringify(d.config ?? {}, null, 2)); }
    catch (e) { toast(errText(e), true); }
  };
  const saveCfg = async (id: string) => {
    let cfg: any; try { cfg = JSON.parse(cfgText); } catch { toast("Config must be valid JSON.", true); return; }
    await act(`/v1/skills/${id}/configure`, { config: cfg }, "Skill config saved.");
    setOpenId(""); setDetail(null);
  };
  const validateImport = async () => {
    setPreview(null);
    try { const r = await post("/v1/skills/import", { path: impPath, dry_run: true }); setPreview(r.preview ?? r); }
    catch (e) { toast(errText(e), true); }
  };
  const installImport = async () => {
    const r = await act("/v1/skills/import", { path: impPath, dry_run: false }, "Skill installed — enable it when you're ready.");
    if (r) { setPreview(null); setImpPath(""); }
  };
  const enabledCount = skills.filter((x) => x.status === "enabled").length;
  const disabledCount = skills.filter((x) => x.status === "disabled").length;
  const learnedCount = skills.filter((x) => x.type === "learned").length;
  const usedCount = skills.filter((x) => (x.usage_count ?? 0) > 0).length;
  // v13.26.12: library skills that shipped disabled-by-default and are still
  // off — the owner kept asking where the 3,000+ skills went. Say it plainly
  // on the page itself (see the .sk-notice bar under the stats).
  const offLibraryCount = skills.filter((x) => x.manifest?.initial_status === "disabled" && x.status === "disabled").length;
  const SKILL_RENDER_CAP = 120;  // the library is 3,000+ skills — render a page, search narrows
  const shownSkills = skills.filter((x) => {
    if (libFilter === "library" && x.source !== "builtin" && x.source !== "imported") return false;
    if (libFilter === "installed" && x.status !== "enabled" && x.status !== "installed") return false;
    if (libFilter === "my" && x.source !== "user" && x.source !== "learned" && x.type !== "learned") return false;
    if (libFilter === "pending" && x.type !== "learned") return false;
    if (libQuery.trim()) {
      const hay = `${x.name} ${x.id} ${x.description ?? ""}`.toLowerCase();
      if (!hay.includes(libQuery.trim().toLowerCase())) return false;
    }
    return true;
  }).sort((a, b) => {
    if (libFilter === "history") return (b.last_used ?? 0) - (a.last_used ?? 0);
    if (!sortKey) return 0;
    if (sortKey === "name") return sortDir * String(a.name).localeCompare(String(b.name));
    if (sortKey === "usage") return sortDir * ((a.usage_count ?? 0) - (b.usage_count ?? 0));
    return sortDir * ((a.last_used ?? 0) - (b.last_used ?? 0));
  });
  const toggleSort = (k: string) => { if (sortKey === k) setSortDir(-sortDir); else { setSortKey(k); setSortDir(k === "name" ? 1 : -1); } };
  const focusImport = () => {
    document.getElementById("sk-import-panel")?.scrollIntoView({ behavior: "smooth", block: "start" });
    setTimeout(() => document.getElementById("sk-import-input")?.focus(), 350);
  };
  const createSkill = () => {
    // AURA's real creation path: it drafts learned skills from successful
    // multi-step runs (Pending approvals below) — authored skills arrive via
    // Import. No fake editor: point at the real panel and say so plainly.
    document.getElementById("sk-drafts-panel")?.scrollIntoView({ behavior: "smooth", block: "start" });
    toast(drafts.length
      ? "AURA drafted new skills from your successful runs — approve below to create yours."
      : "AURA creates learned skills automatically from successful multi-step runs — ask it to do a job, then approve the draft in Pending. To add your own skill file, use Import Skill.");
  };
  const TABS = [
    ["all", "All Skills", LayoutGrid],
    ["library", "Library", Layers],
    ["installed", "Installed", Download],
    ["my", "My Skills", User],
    ["pending", "Pending", Clock],
    ["history", "History", RotateCcw],
  ] as const;
  return <div className="sk-page">
    <div className="sk-hero">
      <div className="sk-hero-l">
        <div className="sk-hero-ico"><Sparkles size={26} /></div>
        <div>
          <h3 className="sk-hero-title">Skills</h3>
          <div className="sk-hero-sub">Manage, install and use powerful Skills.</div>
        </div>
      </div>
      <div className="sk-hero-actions">
        <button className="sk-btn sk-btn-import" onClick={focusImport}><Upload size={15} /> Import Skill</button>
        <button className="sk-btn sk-btn-create" onClick={createSkill}><Plus size={15} /> Create Skill</button>
      </div>
    </div>
    {err && <div className="hl-note" style={{ marginBottom: 12 }}>{err}</div>}
    <div className="sk-tabsbar">
      <div className="sk-tabs">
        {TABS.map(([id, label, Icon]) => <button key={id} className={"sk-tab" + (libFilter === id ? " active" : "")} onClick={() => setLibFilter(id)}><Icon size={14} /> {label}{id === "pending" && drafts.length > 0 ? <span className="sk-tab-n">{drafts.length}</span> : null}</button>)}
      </div>
      <div className="sk-search"><Search size={15} /><input placeholder="Search skills…" value={libQuery} onChange={(e) => setLibQuery(e.target.value)} /></div>
    </div>
    <div className="sk-statsbar">
      <div className="sk-stat6"><span className="ic blue"><Package size={16} /></span><span><b>{skills.length}</b><small>Total Skills</small></span></div>
      <div className="sk-stat6"><span className="ic green"><CheckCircle2 size={16} /></span><span><b>{enabledCount}</b><small>Active</small></span></div>
      <div className="sk-stat6"><span className="ic grey"><Pause size={16} /></span><span><b>{disabledCount}</b><small>Disabled</small></span></div>
      <div className="sk-stat6"><span className="ic violet"><GraduationCap size={16} /></span><span><b>{learnedCount}</b><small>Learned</small></span></div>
      <div className="sk-stat6"><span className="ic amber"><Clock size={16} /></span><span><b>{drafts.length}</b><small>Pending</small></span></div>
      <div className="sk-stat6"><span className="ic cyan"><Activity size={16} /></span><span><b>{usedCount}</b><small>Recent Usage</small></span></div>
    </div>
    {offLibraryCount > 0 && !libNoticeHidden && <div className="sk-notice">
      <Sparkles size={16} />
      <span><b>{offLibraryCount.toLocaleString()} library skills are installed but OFF.</b> This is by design — AURA only loads a skill you switch on, so it never follows the wrong instructions by accident. Flip any row's switch to activate that skill (the choice is remembered), then simply ask AURA in chat or voice. Use Search to find skills fast — try “logo”, “youtube”, “pdf”.</span>
      <button className="mini" onClick={() => { setLibFilter("library"); setLibQuery(""); }}>Browse library skills</button>
      <button className="sk-notice-x" aria-label="Dismiss" onClick={() => { setLibNoticeHidden(true); try { localStorage.setItem("aura-lib-notice", "1"); } catch {} }}>×</button>
    </div>}
    {!!shownSkills.length && <div className="sk-tablewrap">
      {shownSkills.length > SKILL_RENDER_CAP && <div className="hl-note" style={{ marginBottom: 10 }}>Showing {SKILL_RENDER_CAP} of {shownSkills.length} skills — refine with Search.</div>}
      <table className="sk-table">
        <thead><tr>
          <th className="sk-th-num">#</th>
          <th><button className="sk-sort" onClick={() => toggleSort("name")}>Skill Name{sortKey === "name" ? (sortDir === 1 ? <ChevronUp size={12} /> : <ChevronDown size={12} />) : null}</button></th>
          <th>Type</th>
          <th>Category</th>
          <th>Version</th>
          <th>Status</th>
          <th><button className="sk-sort" onClick={() => toggleSort("used")}>Last Used{sortKey === "used" ? (sortDir === 1 ? <ChevronUp size={12} /> : <ChevronDown size={12} />) : null}</button></th>
          <th><button className="sk-sort" onClick={() => toggleSort("usage")}>Usage Count{sortKey === "usage" ? (sortDir === 1 ? <ChevronUp size={12} /> : <ChevronDown size={12} />) : null}</button></th>
          <th className="sk-th-act">Actions</th>
        </tr></thead>
        <tbody>
          {shownSkills.slice(0, SKILL_RENDER_CAP).map((s, i) => { const Icon = skillIcon(s); const cat = skillCategory(s); const isOpen = openId === s.id; return <Fragment key={s.id}>
            <tr className={isOpen ? "open" : ""}>
              <td className="sk-td-num">{i + 1}</td>
              <td><div className="sk-namecell"><span className={"sk-tile theme-" + SK_THEMES[i % SK_THEMES.length]}><Icon size={17} /></span><span className="sk-namecell-t"><b>{s.name}</b><small>{s.description}</small></span></div></td>
              <td><span className={"sk-typepill t-" + s.type}>{SK_TYPE_LABEL[s.type] ?? s.type}</span></td>
              <td><span className={"sk-catpill " + catPillClass(cat)}>{cat}</span></td>
              <td className="sk-td-ver">v{s.version ?? "—"}</td>
              <td>{skillStatusPill(s)}</td>
              <td className="sk-td-dim">{fmtWhen(s.last_used)}</td>
              <td className="sk-td-dim">{s.usage_count ?? 0}</td>
              <td><div className="sk-rowact">
                <button className={"sk-toggle" + (s.status === "enabled" ? " on" : "")} role="switch" aria-checked={s.status === "enabled"} aria-label={s.status === "enabled" ? `Disable ${s.name}` : `Enable ${s.name}`} onClick={() => s.status === "enabled" ? act(`/v1/skills/${s.id}/disable`, {}, "Skill disabled.") : act(`/v1/skills/${s.id}/enable`, {}, "Skill enabled.")}><i /></button>
                <div className="sk-kebabwrap">
                  <button className="sk-kebab" aria-label={`More actions for ${s.name}`} onClick={() => setMenuId(menuId === s.id ? "" : s.id)}><EllipsisVertical size={15} /></button>
                  {menuId === s.id && <div className="sk-menu">
                    <button onClick={() => { setMenuId(""); openDetail(s.id); }}>{isOpen ? "Hide details" : "Details"}</button>
                    {s.source !== "builtin" && <button className="danger" onClick={async () => { setMenuId(""); if (confirm(`Remove skill "${s.name}"? This deletes its registration (and its imported files).`)) { try { await del(`/v1/skills/${s.id}`); toast("Skill removed."); load(); } catch (e) { toast(errText(e), true); } } }}>Remove</button>}
                    <div className="sk-menu-meta">v{s.version ?? "—"} · {(s.tools ?? []).length} tool(s) · Used {s.usage_count ?? 0}× ({s.success_count ?? 0} ok, {s.failure_count ?? 0} failed)</div>
                  </div>}
                </div>
              </div></td>
            </tr>
            {isOpen && detail && <tr className="sk-detailrow"><td colSpan={9}><div style={{ color: "#9fb2ba", fontSize: 12 }}>
              Source: {detail.source} · trust: {detail.trust_level} · tools: {(detail.tools ?? []).join(", ") || "—"}
            </div>
            {detail.type === "learned" && detail.manifest?.instructions &&
              <pre style={{ whiteSpace: "pre-wrap", fontSize: 12, color: "#c3d3db", margin: "8px 0" }}>{String(detail.manifest.instructions).slice(0, 1500)}</pre>}
            {detail.type === "knowledge" &&
              <div style={{ color: "#9fb2ba", fontSize: 12, marginTop: 6 }}>Instructions load from its SKILL.md only when a request matches this skill.</div>}
            {detail.type === "executable" && <div style={{ marginTop: 8 }}>
              <div className="hl-note">Executable skill: code runs in a separate process ONLY when (1) execution is turned on in the “Executable execution” card below, (2) this exact package version is trusted, and (3) the skill is enabled. A separate process is <b>not a sandbox</b> — while it runs, the code has your PC's privileges. Tools: {(detail.execution?.tools ?? []).join(", ") || "—"}.</div>
              {!!detail.execution?.reasons?.length && <div style={{ fontSize: 12, color: "#e5b85c", marginTop: 4 }}>Not ready: {detail.execution.reasons.join(" · ")}</div>}
              {detail.execution?.ready && <div style={{ fontSize: 12, color: "#7fb069", marginTop: 4 }}>Ready to run — type a goal above and press Run.</div>}
              {!detail.execution?.trusted && <button className="mini danger" style={{ marginTop: 6 }} onClick={async () => { if (confirm(`Trust "${s.name}" exactly as it is now? Its code will be able to run on this PC when you execute it. Any later file change voids this trust.`)) { await act(`/v1/skills/executable-trust`, { id: s.id }, "Package trusted."); setOpenId(""); setDetail(null); } }}>Trust this package</button>}
            </div>}
            <div style={{ display: "flex", gap: 6, marginTop: 8, flexWrap: "wrap" }}>
              <input className="smallin" style={{ flex: 1, minWidth: 220 }} placeholder="Try it: type a goal for this skill…" value={tryGoal} onChange={(e) => setTryGoal(e.target.value)} />
              <button className="mini" disabled={!tryGoal.trim() || (detail.type === "executable" && !detail.execution?.ready)} onClick={async () => { const r = await act(`/v1/skills/${s.id}/execute`, { goal: tryGoal.trim() }); if (r && !r.error) { if (r.result !== undefined) toast(`Skill result: ${JSON.stringify(r.result).slice(0, 160)}`); else if (r.error) toast(`Skill run: ${String(r.error.message ?? r.error).slice(0, 160)}`, true); else toast(`Skill run finished: ${r.state ?? "done"}`); } }}>Run with this skill</button>
            </div>
            <label style={{ display: "block", marginTop: 10, fontSize: 12, color: "#9fb2ba" }}>Config (JSON — never put secrets here; they don't belong in skill config)
              <textarea className="smallin" rows={3} style={{ marginTop: 4, fontFamily: "var(--mono)", fontSize: 11 }} value={cfgText} onChange={(e) => setCfgText(e.target.value)} /></label>
            <button className="mini" style={{ marginTop: 6 }} onClick={() => saveCfg(s.id)}>Save config</button>
            {!!detail.recent_history?.length && <div style={{ marginTop: 10 }}>
              <div style={{ fontSize: 12, color: "#9fb2ba", marginBottom: 4 }}>Recent runs</div>
              {detail.recent_history.map((h: any) => <div key={h.id} style={{ fontSize: 12, color: "#c3d3db" }}>
                {fmtWhen(h.started_at)} — {h.execution_status}{h.error_summary ? ` · ${h.error_summary}` : ""}
              </div>)}
            </div>}</td></tr>}
          </Fragment>; })}
        </tbody>
      </table>
    </div>}
    {!skills.length && !err && <div className="hl-note" style={{ marginBottom: 12 }}>No skills registered yet — import one below to get started.</div>}
    {!!skills.length && !shownSkills.length && <div className="hl-note" style={{ marginBottom: 12 }}>No skills match this filter{libQuery.trim() ? ` for “${libQuery.trim()}”` : ""}.</div>}

    {!!drafts.length && <div id="sk-drafts-panel" className="card sk-sect a" style={{ marginBottom: 14 }}>
      <h4><Trophy size={16} style={{ verticalAlign: "-3px", color: "#e5b85c" }} /> Pending approvals — learned from successful runs</h4>
      <div style={{ color: "#8b98a0", marginBottom: 8 }}>AURA noticed a multi-step job that worked and drafted a reusable routine. Nothing runs until you approve it — press <b>Approve &amp; enable</b> to keep it as a learned skill, or Reject to throw it away.</div>
      {drafts.map((d) => { const pr = d.proposed ?? {}; return <div key={d.id} className="row-item">
        <b style={{ color: "#d7dee2", fontSize: 13 }}>{pr.name}</b>
        <div style={{ color: "#8b98a0", marginTop: 2 }}>{pr.description}</div>
        <div style={{ color: "#6d7a80", marginTop: 2, fontSize: 11 }}>
          Tools: {(pr.tools ?? []).join(", ")} · Parameters: {(pr.parameters ?? []).map((x: any) => x.name).join(", ") || "none"} · drafted {fmtWhen(d.created_at)}
        </div>
        <pre style={{ whiteSpace: "pre-wrap", fontSize: 11, color: "#9fb2ba", margin: "6px 0" }}>{String(pr.instructions ?? "").slice(0, 1200)}</pre>
        <div style={{ display: "flex", gap: 6 }}>
          <button className="mini" onClick={() => act(`/v1/skills/drafts/${d.id}/approve`, {}, "Learned skill approved and enabled.")}>Approve &amp; enable</button>
          <button className="mini danger" onClick={() => act(`/v1/skills/drafts/${d.id}/reject`, {}, "Draft rejected.")}>Reject</button>
        </div>
      </div>; })}
    </div>}
    <div id="sk-import-panel" className="card sk-sect b" style={{ marginBottom: 18 }}>
      <h4><Upload size={16} style={{ verticalAlign: "-3px" }} /> Import a skill — step 1: add your own</h4>
      <div style={{ color: "#8b98a0", marginBottom: 8 }}>Point AURA at a skill folder or ZIP on this PC (a folder with SKILL.md for knowledge skills, or skill.json + code for executable ones). Press Validate to check it first — installing never switches a skill on automatically; you press Enable on its card when you're ready.</div>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        <input className="smallin" style={{ flex: 1, minWidth: 260 }} placeholder="C:\Users\you\my-skill  or  C:\Users\you\my-skill.zip" id="sk-import-input" value={impPath} onChange={(e) => setImpPath(e.target.value)} />
        <button className="mini" disabled={!impPath.trim()} onClick={validateImport}>Validate</button>
        <button className="mini" disabled={!impPath.trim() || !preview} onClick={installImport}>Install</button>
      </div>
      {preview && <div style={{ marginTop: 10, fontSize: 12, color: "#9fb2ba" }}>
        <div><b style={{ color: "#d7dee2" }}>{preview.manifest?.name}</b> ({preview.kind}) · v{preview.manifest?.version} · {preview.file_count} files · digest {preview.digest}…</div>
        <div style={{ marginTop: 2 }}>{preview.manifest?.description}</div>
        {!!preview.warnings?.length && preview.warnings.map((w: string) => <div key={w} className="hl-note" style={{ marginTop: 6 }}>{w}</div>)}
      </div>}
    </div>
    <div className="card sk-sect e" style={{ marginBottom: 14 }}>
      <h4><Terminal size={16} style={{ verticalAlign: "-3px" }} /> Executable execution</h4>
      <div style={{ color: "#8b98a0", marginBottom: 8 }}>
        Currently <b style={{ color: stats?.executable_execution_enabled ? "#c9803a" : "#7fb069" }}>{stats?.executable_execution_enabled ? "ON" : "OFF"}</b> (default OFF).
        Even when ON, an executable skill runs only if it is enabled AND you trusted its exact package version in its details.
        A separate process is <b>not a sandbox</b> — trusted code runs with your PC's privileges while it runs.
      </div>
      <button className={"mini" + (stats?.executable_execution_enabled ? " danger" : "")} onClick={async () => {
        const turnOn = !stats?.executable_execution_enabled;
        if (turnOn && !confirm("Turn ON executable-skill execution? Skills you trusted can then run code on this PC (separate process, timeout-killed — still not a sandbox). Leave it OFF unless you need it.")) return;
        await act("/v1/skills/executable-set", { enabled: turnOn }, turnOn ? "Executable execution is ON." : "Executable execution is OFF.");
      }}>{stats?.executable_execution_enabled ? "Turn OFF" : "Turn ON (I understand the risk)"}</button>
    </div>
    <div className="card sk-sect c" style={{ marginBottom: 14 }}>
      <h4><Store size={16} style={{ verticalAlign: "-3px" }} /> Marketplace — step 1 (alternative): get skills online</h4>
      <div style={{ color: "#8b98a0", marginBottom: 8 }}>Browse a skill index (an https JSON file listing packages with SHA-256 pins). Installing only downloads + validates + installs DISABLED — nothing runs from there until you enable it.</div>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        <input className="smallin" style={{ flex: 1, minWidth: 260 }} placeholder="https://example.com/aura-skills/index.json" value={mktUrl} onChange={(e) => setMktUrl(e.target.value)} />
        <button className="mini" disabled={!mktUrl.trim()} onClick={async () => { try { const r = await post("/v1/skills/marketplace", { url: mktUrl.trim() }); setMktEntries(r.entries ?? []); if (!(r.entries ?? []).length) toast("Index loaded — no skills listed."); } catch (e) { toast(errText(e), true); } }}>Browse</button>
      </div>
      {!!mktEntries.length && <div style={{ marginTop: 10 }}>
        {mktEntries.map((e: any) => <div key={e.id} className="row-item">
          <b style={{ color: "#d7dee2", fontSize: 13 }}>{e.name}</b>
          <span className="chip dim" style={{ marginLeft: 6, fontFamily: "var(--mono)", fontSize: 10 }}>{e.id}</span>
          <div style={{ color: "#8b98a0", marginTop: 2 }}>{e.description}</div>
          <div style={{ color: "#6d7a80", marginTop: 2, fontSize: 11 }}>v{e.version} · sha256 {String(e.sha256).slice(0, 12)}…</div>
          <button className="mini" style={{ marginTop: 6 }} onClick={async () => { const r = await act("/v1/skills/marketplace-install", { url: e.url, sha256: e.sha256 }, "Installed from marketplace — enable it in the library when ready."); if (r) setMktEntries([]); }}>Install (disabled)</button>
        </div>)}
      </div>}
    </div>
    <div className="card sk-sect d" style={{ marginBottom: 18 }}>
      <h4><RefreshCw size={16} style={{ verticalAlign: "-3px" }} /> Library sync (cloud folder)</h4>
      <div style={{ color: "#8b98a0", marginBottom: 8 }}>Export your whole skill library into a folder — point it at a <b>Google Drive or Dropbox synced folder</b> and your skills follow you to your other PC. Importing on the other side lands everything DISABLED; identical skills are skipped.</div>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        <input className="smallin" style={{ flex: 1, minWidth: 260 }} placeholder="C:\Users\you\Google Drive\AURA-skills" value={syncPath} onChange={(e) => setSyncPath(e.target.value)} />
        <button className="mini" disabled={!syncPath.trim()} onClick={async () => { const r = await act("/v1/skills/sync-export", { path: syncPath.trim() }); if (r) setSyncMsg(`Exported ${r.count} skill(s) to ${r.folder}`); }}>Export library</button>
        <button className="mini" disabled={!syncPath.trim()} onClick={async () => { const r = await act("/v1/skills/sync-import", { path: syncPath.trim() }); if (r) setSyncMsg(`Imported: ${(r.imported ?? []).join(", ") || "none"} · skipped: ${(r.skipped ?? []).join(", ") || "none"}`); }}>Import library</button>
      </div>
      {syncMsg && <div style={{ marginTop: 8, fontSize: 12, color: "#9fb2ba" }}>{syncMsg}</div>}
    </div>
  </div>;
}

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
    <SkillLibrary />
    <div className="sk-tools-head">
      <span className="sk-icon sm"><Wrench size={24} /></span>
      <div>
        <h4 style={{ margin: 0, color: "#f2f7fb", fontSize: 17 }}>Built-in tools</h4>
        <div className="hl-note" style={{ margin: 0, paddingTop: 2 }}>Ask AURA in chat or out loud, in your own words — everything below runs right away when you ask; there are no permission cards to approve anymore. The only thing it will never do is run raw shell commands (run_shell stays blocked for safety).</div>
      </div>
    </div>
    <div className="sk-filters">
      <div className="sk-search"><Search size={15} /><input placeholder="Search what AURA can do…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      {([["all", "Everything", LayoutGrid], ["auto", "Runs instantly", Zap], ["voice", "By voice", Mic]] as const).map(([id, label, Icon]) =>
        <button key={id} className={"sk-chipf" + (filter === id ? " active" : "")} onClick={() => setFilter(id)}><Icon size={14} /> {label}</button>)}
    </div>
    {categories.map((cat, ci) => { const g = SKILL_GROUPS[cat] ?? { label: cat, sub: "Other useful jobs." }; const CatIcon = CATEGORY_ICONS[cat] ?? Wrench; const theme = SK_THEMES[ci % SK_THEMES.length]; const inCat = shown.filter((t) => t.category === cat); return <div key={cat} className={`card tl-cat theme-${theme}`}>
      <div className="tl-cat-head">
        <span className="sk-icon sm"><CatIcon size={21} /></span>
        <span><b style={{ color: "#eef4f8", fontSize: 15 }}>{g.label}</b>
        <div style={{ color: "#7d8b94", fontSize: 12 }}>{g.sub}</div></span>
        <span className="sk-badge blue" style={{ marginLeft: "auto" }}>{inCat.length} tool{inCat.length === 1 ? "" : "s"}</span>
      </div>
      <div className="tl-grid">
      {inCat.map((t) => { const TIcon = toolIcon(t); return <div key={t.verb} className="tl-card">
        <span className="tl-icon"><TIcon size={20} /></span>
        <div style={{ minWidth: 0 }}>
          <div className="tl-name">{humanizeVerb(t.verb)} <span className="tl-verb">{t.verb}</span>
            {t.voice && <span className="sk-badge blue" style={{ marginLeft: 6 }}><Mic size={11} /> by voice</span>}</div>
          <div className="tl-desc">{t.description}</div>
          {t.args && t.args !== "—" && t.args !== "none" && <div className="tl-args">Needs: {t.args}</div>}
          <div style={{ marginTop: 6 }}>{t.verdict === "DENY"
            ? <span className="sk-badge amber"><Ban size={11} /> not allowed</span>
            : <span className="sk-badge green"><Zap size={11} /> runs instantly</span>}</div>
        </div>
      </div>; })}
      </div>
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
    <div className="grid g4"><div className="card"><h4>CPU</h4><div className="big">{d.cpu.percent == null ? '—' : `${d.cpu.percent}%`}</div><div className="sub">{d.cpu.cores == null ? 'core count unavailable' : `${d.cpu.cores} logical cores`}</div>{d.cpu.percent != null && <Meter v={d.cpu.percent} />}</div><div className="card"><h4>Memory</h4><div className="big">{d.memory.percent == null ? '—' : `${d.memory.percent}%`}</div><div className="sub">{d.memory.used_gb == null ? 'measurement unavailable' : `${d.memory.used_gb} / ${d.memory.total_gb} GB`}</div>{d.memory.percent != null && <Meter v={d.memory.percent} />}</div><div className="card"><h4>Network</h4><div className="big" style={{ fontSize: 22 }}>{d.network.recv_mb == null ? 'unavailable' : `↓ ${d.network.recv_mb} MB received`}</div><div className="sub">{d.network.sent_mb == null ? 'totals unavailable' : `↑ ${d.network.sent_mb} MB sent · live speed not measured`}</div></div><div className="card"><h4>Disk (data root)</h4><div className="big">{d.disk.free_gb == null ? '—' : `${d.disk.free_gb} GB`}</div><div className="sub">{d.disk.total_gb == null ? 'unavailable' : `free of ${d.disk.total_gb} GB`}</div></div></div>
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
