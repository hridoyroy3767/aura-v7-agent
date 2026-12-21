/**
 * Persona Studio — the Maya-style character + voice settings.
 *
 * Picks the identity (character), its voice engine/voice, language and the
 * reviewed communication style. Everything persists through lib/characters.
 */
import { useEffect, useState } from 'react'
import {
  CHARACTERS, CHARACTER_IDS, VOICE_ENGINES, VOICE_NAMES,
  characterDisplayName, loadCharacter, saveCharacter,
  type CharacterId, type CharacterSettings, type VoiceEngine, type VoiceName,
} from '../../lib/characters'
import { loadPersona, PERSONA_OPTIONS, savePersona } from '../../lib/persona'
import type { PersonaId } from '../../lib/ipc'
import './persona-studio.css'

export default function PersonaStudio() {
  const [settings, setSettings] = useState<CharacterSettings>(() => loadCharacter())
  const [style, setStyle] = useState<PersonaId>(() => loadPersona())
  const [savedAt, setSavedAt] = useState<string | null>(null)

  useEffect(() => {
    if (!savedAt) return
    const timer = window.setTimeout(() => setSavedAt(null), 2600)
    return () => window.clearTimeout(timer)
  }, [savedAt])

  function update(next: Partial<CharacterSettings>) {
    setSettings((current) => {
      const merged = saveCharacter({ ...current, ...next })
      setSavedAt('সংরক্ষিত ✓')
      return merged
    })
  }

  function chooseCharacter(id: CharacterId) {
    const base = CHARACTERS[id]
    update({
      characterId: id,
      voiceEngine: base.defaultEngine,
      voiceName: base.defaultVoice,
      language: base.language,
      style: base.defaultStyle,
    })
    setStyle(base.defaultStyle)
    savePersona(base.defaultStyle)
  }

  const active = CHARACTERS[settings.characterId]

  return (
    <section className="pstudio" aria-labelledby="pstudio-title">
      <header className="pstudio-head">
        <div>
          <p className="pstudio-eyebrow">PERSONA & VOICE · AURA</p>
          <h3 id="pstudio-title">রূপ ও গলা</h3>
          <p>পার্সোনা শুধু কথা বলার ধরন ও গলা বদলায় — অনুমতি, নিরাপত্তা বা ক্ষমতা বদলায় না।</p>
        </div>
        {savedAt && <span className="pstudio-saved" role="status">{savedAt}</span>}
      </header>

      <div className="pstudio-grid" role="radiogroup" aria-label="পার্সোনা বেছে নাও">
        {CHARACTER_IDS.map((id) => {
          const character = CHARACTERS[id]
          return (
            <button key={id} type="button" role="radio" aria-checked={settings.characterId === id}
              className={`pstudio-card ${settings.characterId === id ? 'selected' : ''}`}
              style={{ ['--char-accent' as string]: character.accent }}
              onClick={() => chooseCharacter(id)}>
              <span className="pstudio-avatar" aria-hidden>{character.name.slice(0, 1)}</span>
              <b>{character.name}</b>
              <small>{character.title}</small>
              <p>{character.description}</p>
              <span className="pstudio-voice-chip">{character.defaultVoice}</span>
            </button>
          )
        })}
      </div>

      <div className="pstudio-detail">
        <label className="pstudio-field">
          <span>ডাকার নাম</span>
          {settings.characterId === 'custom' ? (
            <input value={settings.customName} maxLength={40} placeholder="নিজের নাম দাও"
              onChange={(e) => update({ customName: e.target.value })} />
          ) : (
            <input value={characterDisplayName(settings)} readOnly aria-readonly="true" />
          )}
        </label>
        <label className="pstudio-field">
          <span>ভয়েস ইঞ্জিন</span>
          <select value={settings.voiceEngine} onChange={(e) => update({ voiceEngine: e.target.value as VoiceEngine })}>
            {VOICE_ENGINES.map((engine) => <option key={engine} value={engine}>{engine}</option>)}
          </select>
        </label>
        <label className="pstudio-field">
          <span>গলা (Voice)</span>
          <select value={settings.voiceName} onChange={(e) => update({ voiceName: e.target.value as VoiceName })}>
            {VOICE_NAMES.map((voice) => <option key={voice} value={voice}>{voice}</option>)}
          </select>
        </label>
        <label className="pstudio-field">
          <span>ভাষা</span>
          <input value={settings.language} maxLength={40} onChange={(e) => update({ language: e.target.value })} />
        </label>
      </div>

      <div className="pstudio-style">
        <h4>কথার স্টাইল (reviewed profile)</h4>
        <div className="pstudio-style-row" role="radiogroup" aria-label="কথার স্টাইল">
          {PERSONA_OPTIONS.map((option) => (
            <button key={option.id} type="button" role="radio" aria-checked={style === option.id}
              className={`pstudio-style-btn ${style === option.id ? 'selected' : ''}`}
              onClick={() => {
                setStyle(option.id)
                savePersona(option.id)
                update({ style: option.id })
              }}>
              <b>{option.label}</b>
              <small>{option.description}</small>
            </button>
          ))}
        </div>
      </div>

      <blockquote className="pstudio-preview" aria-label="প্রিভিউ">
        “{active.wakeLine}”
        <footer>{characterDisplayName(settings)} · {settings.voiceName} · {settings.language}</footer>
      </blockquote>
    </section>
  )
}
