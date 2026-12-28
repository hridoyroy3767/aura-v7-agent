// v13.25.1 — Settings → Voice values for the LIVE session bootstrap.
//
// Before this module the Voice settings section was display-only: the page
// saved inputDeviceId / outputDeviceId / vadSensitivity / allowInterruption
// and nothing ever read them back (only the voice name + model were read,
// inline in VoiceEngine). This pure parser is the single read path now:
// VoiceEngine feeds its JSON to readLiveVoiceSettings() and passes every
// field on — devices to getUserMedia / AudioContext.setSinkId, sensitivity
// to the Rust token mint (which stamps realtimeInputConfig into the locked
// setup), barge-in to the playback interrupt gate.
//
// Sanitization mirrors the existing trust rules: strings are trimmed and
// capped (device ids are opaque WebRTC ids, never rendered as HTML),
// sensitivity is an allowlist (low|medium|high, anything else = unset so
// Google's default applies), and interruption defaults ON.

export interface LiveVoiceSettings {
  // v13.26.13 — Settings → Voice "Enable voice" gate. Explicit false blocks
  // the manual START path in VoiceEngine; anything else (true, missing,
  // garbage) allows, so older configs keep working exactly as before.
  enabled: boolean;
  voiceName?: string;
  modelId?: string;
  inputDeviceId: string | null;
  outputDeviceId: string | null;
  // 'medium' = Google default (v13.25.6: Google has no MEDIUM enum — Rust omits the block)
  vadSensitivity: 'low' | 'medium' | 'high' | null;
  allowInterruption: boolean;
}

const MAX_LEN = 128;

function cleanString(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const trimmed = value.trim().slice(0, MAX_LEN);
  return trimmed.length > 0 ? trimmed : undefined;
}

export function readLiveVoiceSettings(raw: string | null): LiveVoiceSettings {
  const fallback: LiveVoiceSettings = {
    enabled: true,
    inputDeviceId: null, outputDeviceId: null, vadSensitivity: null, allowInterruption: true,
  };
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw ?? '{}');
  } catch {
    return fallback;
  }
  const settings = (parsed as { settings?: Record<string, unknown> } | null)?.settings;
  const live = (settings?.providers as { geminiLive?: Record<string, unknown> } | undefined)?.geminiLive;
  const enabled = ((settings?.voice ?? null) as { enabled?: unknown } | null)?.enabled !== false;
  if (!live || typeof live !== 'object') return { ...fallback, enabled };
  const sensitivity = typeof live.vadSensitivity === 'string'
    ? live.vadSensitivity.trim().toLowerCase() : '';
  return {
    enabled,
    voiceName: cleanString(live.voice),
    modelId: cleanString(live.modelId),
    inputDeviceId: cleanString(live.inputDeviceId) ?? null,
    outputDeviceId: cleanString(live.outputDeviceId) ?? null,
    vadSensitivity: sensitivity === 'low' || sensitivity === 'medium' || sensitivity === 'high'
      ? sensitivity : null,
    allowInterruption: live.allowInterruption !== false,
  };
}
