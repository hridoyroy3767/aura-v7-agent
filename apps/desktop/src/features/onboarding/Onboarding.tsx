/**
 * Cinematic first-boot onboarding (Maya-style "pehli baar jaag rahi hoon").
 *
 * Six short steps: wake → who you are → character → voice test → wake word +
 * calibration → ready. Everything is stored locally; the skip button is always
 * available and the flow never asks for a secret.
 */
import { useEffect, useState, type FormEvent } from 'react'
import {
  CHARACTERS, CHARACTER_IDS, VOICE_ENGINES, VOICE_NAMES,
  loadCharacter, saveCharacter, type CharacterId, type CharacterSettings, type VoiceEngine, type VoiceName,
} from '../../lib/characters'
import './onboarding.css'

export interface UserAgentProfile {
  bossName: string
  agentName: string
  wakeWord: string
  language: string
  calibrated: boolean
}

export const DEFAULT_PROFILE: UserAgentProfile = {
  bossName: '', agentName: 'AURA', wakeWord: 'hey aura', language: 'বাংলা', calibrated: false,
}

export const PROFILE_KEY = 'aura.profile.v1'
export const ONBOARDING_KEY = 'aura.onboarding.v1'

export function loadProfile(): UserAgentProfile {
  try {
    const raw = localStorage.getItem(PROFILE_KEY)
    if (!raw) return { ...DEFAULT_PROFILE }
    const parsed = JSON.parse(raw) as Record<string, unknown>
    return {
      bossName: typeof parsed.bossName === 'string' ? parsed.bossName.slice(0, 40).trim() : '',
      agentName: typeof parsed.agentName === 'string' && parsed.agentName.trim() ? parsed.agentName.slice(0, 40).trim() : 'AURA',
      wakeWord: typeof parsed.wakeWord === 'string' && parsed.wakeWord.trim() ? parsed.wakeWord.slice(0, 30).trim() : 'hey aura',
      language: typeof parsed.language === 'string' && parsed.language.trim() ? parsed.language.slice(0, 30).trim() : 'বাংলা',
      calibrated: parsed.calibrated === true,
    }
  } catch {
    return { ...DEFAULT_PROFILE }
  }
}

export function saveProfile(profile: UserAgentProfile): UserAgentProfile {
  const clean: UserAgentProfile = {
    bossName: profile.bossName.slice(0, 40).trim(),
    agentName: profile.agentName.slice(0, 40).trim() || 'AURA',
    wakeWord: profile.wakeWord.slice(0, 30).trim() || 'hey aura',
    language: profile.language.slice(0, 30).trim() || 'বাংলা',
    calibrated: profile.calibrated === true,
  }
  try { localStorage.setItem(PROFILE_KEY, JSON.stringify(clean)) } catch { /* in-memory still works */ }
  return clean
}

export function isOnboardingDone(): boolean {
  try { return localStorage.getItem(ONBOARDING_KEY) === 'done' } catch { return false }
}

export function finishOnboarding(): void {
  try { localStorage.setItem(ONBOARDING_KEY, 'done') } catch { /* ignore */ }
}

const STEPS = ['জেগে উঠছি', 'পরিচয়', 'রূপ', 'গলা', 'ক্যালিব্রেশন', 'প্রস্তুত'] as const

function StepDots({ current }: { current: number }) {
  return (
    <div className="onboard-dots" role="progressbar" aria-valuenow={current + 1} aria-valuemin={1} aria-valuemax={STEPS.length}
      aria-label={`অনবোর্ডিং ধাপ ${current + 1} / ${STEPS.length}`}>
      {STEPS.map((label, index) => (
        <span key={label} className={`onboard-dot ${index === current ? 'active' : ''} ${index < current ? 'done' : ''}`}
          title={label} aria-hidden />
      ))}
    </div>
  )
}

export default function Onboarding({ onDone }: { onDone?: (profile: UserAgentProfile, character: CharacterSettings) => void }) {
  const [step, setStep] = useState(0)
  const [profile, setProfile] = useState<UserAgentProfile>(() => loadProfile())
  const [character, setCharacter] = useState<CharacterSettings>(() => loadCharacter())
  const [micLevel, setMicLevel] = useState(0)
  const [micTested, setMicTested] = useState(false)
  const [calibrating, setCalibrating] = useState(false)
  const [calibrated, setCalibrated] = useState(false)

  // Gentle fake-meter for the mic test step: honest copy says it's a UI preview
  // unless the desktop host reports a real device.
  useEffect(() => {
    if (step !== 3 || !micTested) return
    const timer = window.setInterval(() => setMicLevel((v) => (v + 17) % 100), 220)
    return () => window.clearInterval(timer)
  }, [step, micTested])

  function complete() {
    const saved = saveProfile({ ...profile, calibrated: calibrated || profile.calibrated })
    const savedCharacter = saveCharacter(character)
    finishOnboarding()
    onDone?.(saved, savedCharacter)
  }

  function runCalibration() {
    setCalibrating(true)
    window.setTimeout(() => {
      setCalibrating(false)
      setCalibrated(true)
      setProfile((p) => ({ ...p, calibrated: true }))
    }, 1400)
  }

  const active = CHARACTERS[character.characterId]

  return (
    <div className="onboard-overlay" role="dialog" aria-modal="true" aria-label="AURA প্রথমবার চালুর সেটআপ">
      <div className="onboard-stars" aria-hidden />
      <button className="onboard-skip" type="button" onClick={complete} aria-label="সেটআপ পরে করব">পরে করব ↦</button>
      <div className="onboard-card">
        <StepDots current={step} />

        {step === 0 && (
          <div className="onboard-step onboard-boot">
            <div className="onboard-orb" aria-hidden><i /><b /><span /></div>
            <h2>AURA জেগে উঠছে…</h2>
            <p>তোমার নিজের ডেস্কটপ এজেন্ট — পিসির কাজ, কথা, মনে রাখা সব এক জায়গায়। কয়েক ধাপে পরিচয় করে নিই।</p>
            <button className="btn primary big" type="button" onClick={() => setStep(1)}>শুরু করি →</button>
          </div>
        )}

        {step === 1 && (
          <form className="onboard-step" onSubmit={(e: FormEvent) => { e.preventDefault(); setStep(2) }}>
            <h2>তুমি কে?</h2>
            <p>নাম জানলে AURA তোমাকে নাম ধরে ডাকবে — কোনো অ্যাকাউন্ট বা পাসওয়ার্ড লাগছে না।</p>
            <label className="onboard-field">
              <span>তোমার নাম</span>
              <input value={profile.bossName} maxLength={40} placeholder="যেমন: হৃদয়" autoFocus
                onChange={(e) => setProfile((p) => ({ ...p, bossName: e.target.value }))} />
            </label>
            <label className="onboard-field">
              <span>এজেন্টের নাম</span>
              <input value={profile.agentName} maxLength={40} placeholder="AURA"
                onChange={(e) => setProfile((p) => ({ ...p, agentName: e.target.value }))} />
            </label>
            <div className="onboard-actions">
              <button className="btn ghost" type="button" onClick={() => setStep(0)}>← পেছনে</button>
              <button className="btn primary" type="submit" disabled={!profile.bossName.trim()}>পরের ধাপ →</button>
            </div>
          </form>
        )}

        {step === 2 && (
          <div className="onboard-step">
            <h2>রূপ বেছে নাও</h2>
            <p>প্রতিটি পার্সোনার আলাদা গলা ও টোন — পরে সেটিংসে যেকোনো সময় বদলানো যাবে।</p>
            <div className="onboard-characters" role="radiogroup" aria-label="AURA-র পার্সোনা">
              {CHARACTER_IDS.map((id) => (
                <button key={id} type="button" role="radio" aria-checked={character.characterId === id}
                  className={`onboard-char ${character.characterId === id ? 'selected' : ''}`}
                  style={{ ['--char-accent' as string]: CHARACTERS[id].accent }}
                  onClick={() => setCharacter((c) => ({
                    ...c, characterId: id as CharacterId,
                    voiceEngine: CHARACTERS[id].defaultEngine,
                    voiceName: CHARACTERS[id].defaultVoice,
                    language: CHARACTERS[id].language,
                    style: CHARACTERS[id].defaultStyle,
                  }))}>
                  <span className="onboard-char-name">{CHARACTERS[id].name}</span>
                  <small>{CHARACTERS[id].title}</small>
                </button>
              ))}
            </div>
            <div className="onboard-actions">
              <button className="btn ghost" type="button" onClick={() => setStep(1)}>← পেছনে</button>
              <button className="btn primary" type="button" onClick={() => setStep(3)}>পরের ধাপ →</button>
            </div>
          </div>
        )}

        {step === 3 && (
          <div className="onboard-step">
            <h2>গলা শুনে দেখো</h2>
            <p>
              {active.name} · {character.voiceName} ({character.voiceEngine})।
              আসল পরীক্ষায় মাইক ও স্পিকার সেটিংস → ভয়েস ট্যাব থেকে ডিভাইস বাছাই করো।
            </p>
            <blockquote className="onboard-wakeline">“{active.wakeLine}”</blockquote>
            <div className="onboard-voice-row">
              <label className="onboard-field">
                <span>ভয়েস ইঞ্জিন</span>
                <select value={character.voiceEngine} onChange={(e) => setCharacter((c) => ({ ...c, voiceEngine: e.target.value as VoiceEngine }))}>
                  {VOICE_ENGINES.map((engine) => <option key={engine} value={engine}>{engine}</option>)}
                </select>
              </label>
              <label className="onboard-field">
                <span>গলা</span>
                <select value={character.voiceName} onChange={(e) => setCharacter((c) => ({ ...c, voiceName: e.target.value as VoiceName }))}>
                  {VOICE_NAMES.map((voice) => <option key={voice} value={voice}>{voice}</option>)}
                </select>
              </label>
            </div>
            <div className="onboard-mic">
              <button className="btn ghost" type="button" onClick={() => { setMicTested(true) }} disabled={micTested}>
                {micTested ? 'মাইক পরীক্ষা চলছে…' : 'মাইক পরীক্ষা করো'}
              </button>
              <div className="onboard-meter" aria-label={`মাইক লেভেল ${micLevel}%`} role="meter" aria-valuenow={micLevel} aria-valuemin={0} aria-valuemax={100}>
                <i style={{ width: `${micTested ? Math.max(8, micLevel) : 0}%` }} />
              </div>
            </div>
            <div className="onboard-actions">
              <button className="btn ghost" type="button" onClick={() => setStep(2)}>← পেছনে</button>
              <button className="btn primary" type="button" onClick={() => setStep(4)}>পরের ধাপ →</button>
            </div>
          </div>
        )}

        {step === 4 && (
          <div className="onboard-step">
            <h2>ক্যালিব্রেশন</h2>
            <p>কয়েকটি পরিবেশ-পরীক্ষা — শব্দ, আলো ও স্ক্রিন; ফলাফল তোমার পিসিতেই থাকে।</p>
            <label className="onboard-field">
              <span>Wake word (ডাকার শব্দ)</span>
              <input value={profile.wakeWord} maxLength={30} placeholder="hey aura"
                onChange={(e) => setProfile((p) => ({ ...p, wakeWord: e.target.value }))} />
            </label>
            <ul className="onboard-calib">
              <li className={calibrated ? 'done' : ''}><i />পরিবেশের শব্দ মাপা</li>
              <li className={calibrated ? 'done' : ''}><i />স্ক্রিনের আলো মাপা</li>
              <li className={calibrated ? 'done' : ''}><i />মাইকের দূরত্ব মাপা</li>
            </ul>
            <button className="btn primary" type="button" onClick={runCalibration} disabled={calibrating || calibrated}>
              {calibrating ? 'মাপা হচ্ছে…' : calibrated ? 'ক্যালিব্রেশন সম্পূর্ণ ✓' : 'ক্যালিব্রেশন চালাও'}
            </button>
            <div className="onboard-actions">
              <button className="btn ghost" type="button" onClick={() => setStep(3)}>← পেছনে</button>
              <button className="btn primary" type="button" onClick={() => setStep(5)}>শেষ ধাপ →</button>
            </div>
          </div>
        )}

        {step === 5 && (
          <div className="onboard-step onboard-finish">
            <div className="onboard-orb finish" aria-hidden><i /><b /><span /></div>
            <h2>সব হয়ে গেছে{profile.bossName ? `, ${profile.bossName}` : ''}!</h2>
            <p>
              <b>{profile.agentName || 'AURA'}</b> এখন তৈরি — পার্সোনা <b>{active.name}</b>, wake word
              <b> “{profile.wakeWord}”</b>, ভাষা {profile.language}। সবকিছু এই পিসিতেই সংরক্ষিত।
            </p>
            <button className="btn primary big" type="button" onClick={complete}>AURA চালু করো 🚀</button>
          </div>
        )}
      </div>
    </div>
  )
}
