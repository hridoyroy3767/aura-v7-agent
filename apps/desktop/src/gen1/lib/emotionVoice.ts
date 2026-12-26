// v13.25 — shell-side helpers for the Emotion & Empathy voice path.
//
// v13.25.10: the coarse LevelBuffer that used to feed level-derived features
// is GONE. Per the §3 correlation contract, audio features are never attached
// to transcripts (Gemini sends no utterance id, so identity cannot be
// proven); voice emotion analysis is text-only. What remains is the local
// on/off flag mirror — the runtime toggle still gates everything.

const FLAG_KEY = 'aura.emotion.enabled';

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
