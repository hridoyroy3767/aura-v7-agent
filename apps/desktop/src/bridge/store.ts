/**
 * Local workspace store — notes, tasks, chat history, reminders, notices,
 * triggers, preferences and research reports, persisted in localStorage.
 * (the reference app kept these in SQLite; AURA keeps the workspace sealed in its own
 * store, so the UI's record surfaces live here until the runtime owns them.)
 */
import type { WorkspaceRecord, Message, SettingValue } from '../ui/api';

const RECORDS = 'aura.ui-records.v1';
const CHAT = 'aura.ui-chat.v1';
const CONFIG = 'aura.ui-config.v1';
const NOTICES = 'aura.ui-notices.v1';
const SCHEDULES = 'aura.ui-schedules.v1';
const TRIGGERS = 'aura.ui-triggers.v1';
const PREFERENCES = 'aura.ui-preferences.v1';
const RESEARCH = 'aura.ui-research.v1';
const BRIEFING = 'aura.ui-briefing.v1';

function read<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return fallback;
    const value = JSON.parse(raw);
    return value ?? fallback;
  } catch {
    return fallback;
  }
}

function write(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* quota or private mode — the in-memory session keeps working */
  }
}

export function uid(): string {
  return crypto.randomUUID?.() ?? `id-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

// ── records (notes / tasks) ─────────────────────────────────────────────────

export function listRecords(kind: string): WorkspaceRecord[] {
  const all = read<WorkspaceRecord[]>(RECORDS, []);
  return all.filter((r) => r.kind === kind);
}

export function createRecord(kind: string, title: string, content: string): WorkspaceRecord {
  const all = read<WorkspaceRecord[]>(RECORDS, []);
  const now = new Date().toISOString();
  const record: WorkspaceRecord = { id: uid(), kind, title, content, status: 'open', created_at: now, updated_at: now };
  write(RECORDS, [record, ...all]);
  return record;
}

export function updateRecord(kind: string, id: string, patch: Partial<WorkspaceRecord>): WorkspaceRecord | null {
  const all = read<WorkspaceRecord[]>(RECORDS, []);
  const index = all.findIndex((r) => r.id === id && r.kind === kind);
  const existing = all[index];
  if (index < 0 || !existing) return null;
  const updated: WorkspaceRecord = { ...existing, ...patch, updated_at: new Date().toISOString() };
  all[index] = updated;
  write(RECORDS, all);
  return updated;
}

export function deleteRecord(kind: string, id: string): boolean {
  const all = read<WorkspaceRecord[]>(RECORDS, []);
  const next = all.filter((r) => !(r.id === id && r.kind === kind));
  write(RECORDS, next);
  return next.length !== all.length;
}

// ── chat sessions ───────────────────────────────────────────────────────────

export function listMessages(session: string): Message[] {
  return read<Record<string, Message[]>>(CHAT, {})[session] ?? [];
}

export function saveMessages(session: string, messages: Message[]): void {
  const all = read<Record<string, Message[]>>(CHAT, {});
  all[session] = messages;
  write(CHAT, all);
}

export function addMessage(session: string, message: Message): void {
  if (readConfig()['save_conversations'] === false) {
    return; // "Save conversations" off — the turn stays in memory only
  }
  saveMessages(session, [...listMessages(session), message]);
}

// ── config values ───────────────────────────────────────────────────────────

export function readConfig(): Record<string, SettingValue> {
  return read<Record<string, SettingValue>>(CONFIG, {});
}

export function writeConfig(values: Record<string, SettingValue>): void {
  write(CONFIG, values);
}

// ── notices / schedules / triggers / preferences / research ─────────────────

export interface Notice { id: string; title: string; body: string; source: string; read: number; created_at: string }
export interface Schedule { id: string; title: string; due_at: string; interval_seconds: number | null; status: string }
export interface Trigger { id: string; name: string; kind: string; target: string; threshold: number; cooldown_seconds: number; enabled: boolean; last_fired?: string }
export interface PreferenceItem { id: string; category: string; value: string }
export interface ResearchReport { id: string; query: string; mode: string; retrieved_at: string; answer: string; sources: { title: string; url: string; snippet: string }[] }

export function listNotices(): Notice[] { return read<Notice[]>(NOTICES, []); }
export function addNotice(title: string, body: string, source = 'local'): Notice {
  const notice: Notice = { id: uid(), title, body, source, read: 0, created_at: new Date().toISOString() };
  write(NOTICES, [notice, ...listNotices()].slice(0, 200));
  return notice;
}
export function markNoticeRead(id: string): void {
  write(NOTICES, listNotices().map((n) => (n.id === id ? { ...n, read: 1 } : n)));
}

export function listSchedules(): Schedule[] { return read<Schedule[]>(SCHEDULES, []); }
export function addSchedule(title: string, due_at: string, interval_seconds: number | null): Schedule {
  const schedule: Schedule = { id: uid(), title, due_at, interval_seconds, status: 'active' };
  write(SCHEDULES, [schedule, ...listSchedules()]);
  return schedule;
}
export function cancelSchedule(id: string): void {
  write(SCHEDULES, listSchedules().map((s) => (s.id === id ? { ...s, status: 'cancelled' } : s)));
}

export function listTriggers(): Trigger[] { return read<Trigger[]>(TRIGGERS, []); }
export function addTrigger(t: Omit<Trigger, 'id'>): Trigger {
  const trigger: Trigger = { ...t, id: uid() };
  write(TRIGGERS, [trigger, ...listTriggers()]);
  return trigger;
}
export function updateTrigger(id: string, patch: Partial<Trigger>): void {
  write(TRIGGERS, listTriggers().map((t) => (t.id === id ? { ...t, ...patch } : t)));
}
export function deleteTrigger(id: string): void {
  write(TRIGGERS, listTriggers().filter((t) => t.id !== id));
}

export function listPreferences(): PreferenceItem[] { return read<PreferenceItem[]>(PREFERENCES, []); }
export function addPreference(category: string, value: string): PreferenceItem {
  const item: PreferenceItem = { id: uid(), category, value };
  write(PREFERENCES, [item, ...listPreferences()]);
  return item;
}
export function updatePreference(id: string, category: string, value: string): void {
  write(PREFERENCES, listPreferences().map((p) => (p.id === id ? { ...p, category, value } : p)));
}
export function deletePreference(id: string): void {
  write(PREFERENCES, listPreferences().filter((p) => p.id !== id));
}

export function listResearch(): ResearchReport[] { return read<ResearchReport[]>(RESEARCH, []); }
export function addResearch(report: ResearchReport): void {
  write(RESEARCH, [report, ...listResearch()].slice(0, 50));
}

export function briefingViewed(): string | null { return read<string | null>(BRIEFING, null); }
export function setBriefingViewed(at: string): void { write(BRIEFING, at); }
