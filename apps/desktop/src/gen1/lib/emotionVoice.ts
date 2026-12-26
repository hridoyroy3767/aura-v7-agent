// v13.25 — shell-side helpers for the Emotion & Empathy voice path.
//
// Gemini Live exposes no pitch/energy API to the shell, but the orb already
// renders mic input-level frames — a rolling buffer of those (mean energy,
// variation, frame rate) is exactly the coarse arousal signal the runtime's
// voice analysis consumes. It is loudness flavor only: no identity, no
// transcript, nothing leaves this page except the numeric features riding
// alongside the user's own final words (which the memory hook already sends
// to the local runtime for extraction).

export interface VoiceFeatures {
  energy: number;
  variation: number;
  rate: number;
  /** v13.25.2 — first→last sample span, so callers can derive a speaking
      rate (transcript chars/sec) instead of misusing the frame rate. */
  spanSec: number;
}

const FLAG_KEY = 'aura.emotion.enabled';
const WINDOW_MS = 6000;
const KEEP_MS = 10000;
const MAX_SAMPLES = 400;
const MIN_SAMPLES = 4;

/** The local mirror of the Settings → Emotion toggle (the runtime store is
    the real gate; this just keeps the shell from posting when it is off).
    Default ON to match the runtime default. */
export function emotionFlagOn(): boolean {
  try {
    return localStorage.getItem(FLAG_KEY) !== '0';
  } catch {
    return true;
  }
}

export function setEmotionFlagLocal(on: boolean): void {
  try {
    localStorage.setItem(FLAG_KEY, on ? '1' : '0');
  } catch {
    /* storage unavailable — the runtime toggle still gates everything */
  }
}

export class LevelBuffer {
  private samples: { level: number; ts: number }[] = [];

  push(level: number, ts: number): void {
    if (!Number.isFinite(level) || !Number.isFinite(ts)) return;
    this.samples.push({ level: Math.max(0, Math.min(1, level)), ts });
    const cutoff = ts - KEEP_MS;
    let drop = 0;
    while (drop < this.samples.length) {
      const first = this.samples[drop];
      if (!first || first.ts >= cutoff) break;
      drop += 1;
    }
    if (drop > 0) this.samples.splice(0, drop);
    if (this.samples.length > MAX_SAMPLES) {
      this.samples.splice(0, this.samples.length - MAX_SAMPLES);
    }
  }

  /** Coarse features over the last WINDOW_MS ending at `now`, or null when
      there is not enough signal yet (silence between turns, cold start). */
  features(now: number): VoiceFeatures | null {
    const win = this.samples.filter((s) => s.ts >= now - WINDOW_MS && s.ts <= now);
    if (win.length < MIN_SAMPLES) return null;
    const mean = win.reduce((acc, s) => acc + s.level, 0) / win.length;
    const variance = win.reduce((acc, s) => acc + (s.level - mean) ** 2, 0) / win.length;
    const first = win[0];
    const last = win[win.length - 1];
    if (!first || !last) return null;
    const spanSec = Math.max(0.5, (last.ts - first.ts) / 1000);
    return {
      energy: mean,
      variation: Math.sqrt(variance),
      rate: win.length / spanSec,
      spanSec,
    };
  }

  clear(): void {
    this.samples = [];
  }

  get size(): number {
    return this.samples.length;
  }
}

/** The one rolling buffer fed by the voice level frames in shim.ts. */
export const voiceLevels = new LevelBuffer();
