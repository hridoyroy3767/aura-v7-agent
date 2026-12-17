import { useEffect, useState } from 'react'
import { invoke, isTauri } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'

export default function CompanionOverlay() {
  const inTauri = isTauri()
  const [pressed, setPressed] = useState(false)
  const [pttEnabled, setPttEnabled] = useState(false)
  const [companionEnabled, setCompanionEnabled] = useState(false)

  useEffect(() => {
    document.documentElement.dataset.auraOverlay = 'true'
    return () => { delete document.documentElement.dataset.auraOverlay }
  }, [])

  useEffect(() => {
    if (!inTauri) return
    let cancelled = false
    let unlistenPtt: (() => void) | undefined
    let unlistenConfig: (() => void) | undefined
    let unlistenCompanion: (() => void) | undefined

    void invoke<string | null>('ptt_shortcut_status')
      .then((shortcut) => { if (!cancelled) setPttEnabled(Boolean(shortcut)) })
      .catch(() => { if (!cancelled) setPttEnabled(false) })
    void invoke<boolean>('companion_overlay_status')
      .then((enabled) => { if (!cancelled) setCompanionEnabled(enabled === true) })
      .catch(() => { if (!cancelled) setCompanionEnabled(false) })

    void listen<boolean>('aura-ptt', (event) => setPressed(event.payload))
      .then((unlisten) => {
        if (cancelled) unlisten()
        else unlistenPtt = unlisten
      })
      .catch(() => {})

    void listen<boolean>('aura-ptt-config', (event) => setPttEnabled(event.payload))
      .then((unlisten) => {
        if (cancelled) unlisten()
        else unlistenConfig = unlisten
      })
      .catch(() => {})
    void listen<boolean>('aura-companion-config', (event) => setCompanionEnabled(event.payload))
      .then((unlisten) => {
        if (cancelled) unlisten()
        else unlistenCompanion = unlisten
      })
      .catch(() => {})

    return () => {
      cancelled = true
      unlistenPtt?.()
      unlistenConfig?.()
      unlistenCompanion?.()
    }
  }, [inTauri])

  async function hide() {
    if (!inTauri) return
    try { await invoke('set_companion_overlay', { enabled: false }) } catch { /* keep the overlay if native hide failed */ }
  }

  const stateLabel = pressed
    ? 'PUSH TO TALK · ACTIVE'
    : pttEnabled ? 'HOLD YOUR SHORTCUT TO TALK' : 'AURA IS HERE'

  return (
    <main className="companion-overlay" data-ptt={pressed ? 'pressed' : 'released'} aria-label="AURA desktop companion" data-tauri-drag-region>
      <div className="companion-overlay-drag" data-tauri-drag-region>
        <div className="companion-orb" aria-hidden="true">
          <i className="companion-orbit companion-orbit-one" />
          <i className="companion-orbit companion-orbit-two" />
          <b className="companion-core"><i /><i /></b>
        </div>
        <div className="companion-overlay-copy">
          <strong>AURA</strong>
          <span aria-live="polite">{stateLabel}</span>
        </div>
      </div>
      {inTauri && companionEnabled && (
        <button className="companion-overlay-hide" type="button" aria-label="Hide desktop companion" onClick={() => void hide()}>
          ×
        </button>
      )}
    </main>
  )
}
