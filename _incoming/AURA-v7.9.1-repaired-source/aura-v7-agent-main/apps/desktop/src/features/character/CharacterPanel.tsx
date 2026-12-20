import { useState } from 'react'
import { loadPersona, PERSONA_OPTIONS, savePersona } from '../../lib/persona'
import './character.css'

export default function CharacterPanel() {
  const [persona, setPersona] = useState(() => loadPersona())

  function choose(id: string) {
    const next = PERSONA_OPTIONS.find((option) => option.id === id)?.id
    if (!next) return
    setPersona(next)
    savePersona(next)
  }

  return (
    <section className="character-page" aria-labelledby="character-title">
      <header className="character-page-head">
        <p className="character-eyebrow">THE CHARACTER · AURA</p>
        <h2 id="character-title">তোমার সঙ্গে কথা বলার ধরন</h2>
        <p>এখানে AURA-র প্রকাশভঙ্গি বেছে নাও। সব profile reviewed; এগুলো permissions বা safety rules বদলাতে পারে না।</p>
      </header>
      <div className="character-layout">
        <div className="character-portrait" aria-label="AURA-র abstract cyan visual identity">
          <div className="character-orbit character-orbit-a" />
          <div className="character-orbit character-orbit-b" />
          <div className="character-aura-core"><span /><i /><b /></div>
          <div className="character-portrait-caption"><i /> AURA · READY TO LISTEN</div>
        </div>
        <div className="character-options-wrap">
          <div className="character-options-title"><span className="settings-kicker">VOICE & PERSONALITY</span><span className="character-selected">{PERSONA_OPTIONS.find((option) => option.id === persona)?.label}</span></div>
          <div className="character-options" role="group" aria-label="AURA-র communication style">
            {PERSONA_OPTIONS.map((option, index) => (
              <button key={option.id} type="button" className={`character-option ${persona === option.id ? 'selected' : ''}`}
                aria-pressed={persona === option.id} onClick={() => choose(option.id)}>
                <span className="character-option-index">0{index + 1}</span>
                <span className="character-option-copy"><b>{option.label}</b><small>{option.description}</small></span>
                <span className="character-option-dot" aria-hidden />
              </button>
            ))}
          </div>
          <p className="character-safety-note"><span aria-hidden>◈</span> Style only. Tool access, consent, policy decisions, and approval requirements are unchanged.</p>
        </div>
      </div>
    </section>
  )
}
