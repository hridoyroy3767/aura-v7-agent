/**
 * v13.25.1 — the Settings → Voice read path. These five values were saved by
 * the settings page but read by NOTHING before this round (display-only).
 * readLiveVoiceSettings() is now the single parser VoiceEngine feeds on.
 */
import { describe, expect, it } from 'vitest';
import { readLiveVoiceSettings } from './voiceSettings';

const wrap = (live: Record<string, unknown>) =>
  JSON.stringify({ settings: { providers: { geminiLive: live } } });

describe('readLiveVoiceSettings', () => {
  it('returns safe defaults for missing or malformed stores', () => {
    const d = { inputDeviceId: null, outputDeviceId: null, vadSensitivity: null, allowInterruption: true };
    expect(readLiveVoiceSettings(null)).toMatchObject(d);
    expect(readLiveVoiceSettings('not json')).toMatchObject(d);
    expect(readLiveVoiceSettings('{}')).toMatchObject(d);
    expect(readLiveVoiceSettings(wrap({}))).toMatchObject(d);
  });

  it('reads every wired field, trimmed', () => {
    const got = readLiveVoiceSettings(wrap({
      voice: ' Kore ', modelId: 'models/gemini-3.8-live',
      inputDeviceId: ' mic-1 ', outputDeviceId: 'spk-2',
      vadSensitivity: 'high', allowInterruption: false,
    }));
    expect(got.voiceName).toBe('Kore');
    expect(got.modelId).toBe('models/gemini-3.8-live');
    expect(got.inputDeviceId).toBe('mic-1');
    expect(got.outputDeviceId).toBe('spk-2');
    expect(got.vadSensitivity).toBe('high');
    expect(got.allowInterruption).toBe(false);
  });

  it('sensitivity is an allowlist: case-insensitive, anything else unset', () => {
    expect(readLiveVoiceSettings(wrap({ vadSensitivity: 'HIGH' })).vadSensitivity).toBe('high');
    expect(readLiveVoiceSettings(wrap({ vadSensitivity: ' Low ' })).vadSensitivity).toBe('low');
    expect(readLiveVoiceSettings(wrap({ vadSensitivity: 'extreme' })).vadSensitivity).toBeNull();
    expect(readLiveVoiceSettings(wrap({ vadSensitivity: 3 })).vadSensitivity).toBeNull();
  });

  it('empty device picks mean system default; non-strings never leak through', () => {
    const got = readLiveVoiceSettings(wrap({ inputDeviceId: '', outputDeviceId: 42, voice: null }));
    expect(got.inputDeviceId).toBeNull();
    expect(got.outputDeviceId).toBeNull();
    expect(got.voiceName).toBeUndefined();
  });

  it('caps hostile-length strings', () => {
    const got = readLiveVoiceSettings(wrap({ inputDeviceId: 'x'.repeat(500) }));
    expect(got.inputDeviceId).toHaveLength(128);
  });

  it('barge-in defaults ON unless explicitly false', () => {
    expect(readLiveVoiceSettings(wrap({})).allowInterruption).toBe(true);
    expect(readLiveVoiceSettings(wrap({ allowInterruption: true })).allowInterruption).toBe(true);
    expect(readLiveVoiceSettings(wrap({ allowInterruption: false })).allowInterruption).toBe(false);
    expect(readLiveVoiceSettings(wrap({ allowInterruption: 'no' })).allowInterruption).toBe(true);
  });
});

describe('voice enable gate (v13.26.13)', () => {
  const wrapVoice = (voice: unknown) => JSON.stringify({ settings: { voice } });

  it('explicit false blocks; true, missing, or garbage allow', () => {
    expect(readLiveVoiceSettings(wrapVoice({ enabled: false })).enabled).toBe(false);
    expect(readLiveVoiceSettings(wrapVoice({ enabled: true })).enabled).toBe(true);
    expect(readLiveVoiceSettings(wrapVoice({})).enabled).toBe(true);
    expect(readLiveVoiceSettings('{}').enabled).toBe(true);
    expect(readLiveVoiceSettings('not json').enabled).toBe(true);
  });

  it('enabled=false is honored even without a geminiLive section', () => {
    expect(readLiveVoiceSettings(wrapVoice({ enabled: false })).enabled).toBe(false);
  });
});
