/**
 * App shell: status chip, safe mode, and the one screen that matters.
 *
 * Contract duty (P1 gate): "the app starts with the runtime down and still shows a usable
 * shell with E_RUNTIME_DOWN". That is why the shell renders first and the health probe is
 * allowed to fail loudly in the header instead of blocking the app.
 */
import { useCallback, useEffect, useState } from 'react'
import CommandCenter from './features/command-center/CommandCenter'
import Dashboard from './features/dashboard/Dashboard'
import UpdateOffer from './features/status/UpdateOffer'
import ScreenHud from './features/screen/ScreenHud'
import MemoryExplorer from './features/memory/MemoryExplorer'
import VoicePanel from './features/voice/VoicePanel'
import { createMock } from './lib/mock'
import { tauriTransport, type Transport } from './lib/ipc'
import { isDev, runtimeTransport } from './lib/runtime'
import './design-system/tokens.css'
import './features/approval/approval.css'
import './features/command-center/cc.css'
import './app.css'

interface Health {
  alive: boolean
  status?: 'ready' | 'degraded'
  checks: Record<string, unknown>
  mode?: string
  note?: string
}

export default function App() {
  // Order matters: Tauri host if we are inside it, else the dev runtime if it is running,
  // else the mock (with a MOCK badge so nobody mistakes it for the real gate).
  const [transport, setTransport] = useState<Transport | null>(null)
  const [runtimeMissing, setRuntimeMissing] = useState(false)
  const offline = transport?.kind === 'mock'
  const [health, setHealth] = useState<Health | null>(null)
  const [runtimeDown, setRuntimeDown] = useState(false)

  useEffect(() => {
    let alive = true
    ;(async () => {
      const host = tauriTransport()
      const rt = host ? null : await runtimeTransport()
      if (alive) {
        // dev, no host, no runtime → the mock is a *fallback*, and the chip must say so
        setRuntimeMissing(!host && !rt && isDev())
        setTransport(host ?? rt ?? createMock())
      }
    })()
    return () => { alive = false }
  }, [])

  const probe = useCallback(async () => {
    if (!transport) return
    const r = await transport.call<Health>('HealthProbe', { deep: false })
    if (!r.ok || !r.result) { setRuntimeDown(true); setHealth(null); return }
    setRuntimeDown(false)
    setHealth(r.result)
  }, [transport])

  useEffect(() => { probe() }, [probe])

  const safeMode = runtimeDown || (health !== null && !health.alive)

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="mark" aria-hidden>◈</span>
          <div>
            <h1>AURA</h1>
            <p>ডেস্কটপ এজেন্ট · প্রম্পট-উইথ-আর্কিটেকচার v7</p>
          </div>
        </div>
        <div className="status">
          {transport?.kind === 'runtime' && <span className="chip good" title="ডেভ সার্ভার → আসল Python পলিসি গেট">RUNTIME</span>}
          {offline && <span className="chip mock" title="ব্রাউজার প্রিভিউ — আসল রানটাইম নয়">MOCK</span>}
          {runtimeMissing && <span className="chip mock" title="ডেভ রানটাইম চলছে না — মক দেখা যাচ্ছে">রানটাইম নেই · mock</span>}
          {safeMode
            ? <span className="chip bad">E_RUNTIME_DOWN · safe mode</span>
            : !transport
              ? <span className="chip">সংযোগ হচ্ছে…</span>
              : health?.alive && health.status === 'degraded'
                ? <span className="chip" title={health.note}>সীমিত · degraded</span>
                : health?.alive
                  ? <span className="chip good">রানটাইম চালু</span>
                  : <span className="chip">সংযোগ হচ্ছে…</span>}
          <button className="chip" onClick={probe} title="আবার যাচাই">↺</button>
        </div>
      </header>

      {!transport ? (
        <main className="safemode"><p>সংযোগ তৈরি হচ্ছে…</p></main>
      ) : safeMode ? (
        <main className="safemode">
          <h2>রানটাইম বন্ধ — কিন্তু অ্যাপ বন্ধ নয়</h2>
          <p>
            এজেন্টের রানটাইম (Python) এখন চলছে না, তাই কোনো কাজ চালানো যাবে না।
            কিছুই হারায়নি — অনুমোদন ছাড়া কিছু চলেও না। হোস্ট তিনবার নিজে থেকে
            রিস্টার্ট করার চেষ্টা করে; না হলে এই স্ক্রিনটাই দিয়ে অ্যাপ খোলা থাকে।
          </p>
          <ol>
            <li>স্ট্যাটাস চিপে চাপ দিয়ে আবার যাচাই করো।</li>
            <li>না হলে <code>python3 runtime/myagent/api/server.py</code> হাতে চালাও।</li>
            <li>লগ: <code>~/.aura/</code> — প্রতিটা অনুরোধের correlation id আছে।</li>
          </ol>
          <button className="btn primary" onClick={probe}>আবার চেষ্টা করো</button>
        </main>
      ) : (
        <main className="main">
          <div className="col">
            <Dashboard transport={transport} offline={offline} />
            <VoicePanel transport={transport} />
            <CommandCenter transport={transport} offline={offline} runtime={transport.kind === 'runtime'} />
            <ScreenHud transport={transport} />
            <MemoryExplorer transport={transport} />
          </div>
          <aside className="side">
            <section className="card">
              <h3>এই অ্যাপে যা কখনো হবে না</h3>
              <ul>
                <li>শেল কমান্ড চালানো — <code>run_shell</code> বলে কিছু নেই</li>
                <li>তোমার অনুমোদন ছাড়া কোনো ফাইল বদলানো বা মেসেজ পাঠানো</li>
                <li>স্ক্রিন/পেজের লেখাকে নির্দেশ মানা</li>
                <li>একই অনুমোদন দুইবার ব্যবহার</li>
              </ul>
            </section>
            <UpdateOffer transport={transport} />
            <section className="card">
              <h3>রানটাইম স্বাস্থ্য</h3>
              {health && (
                <table className="health">
                  <tbody>
                    {Object.entries(health.checks).map(([k, v]) => (
                      <tr key={k}><td>{k}</td><td>{String(v)}</td></tr>
                    ))}
                  </tbody>
                </table>
              )}
              {health?.note && <p className="note" role="status">{health.note}</p>}
            </section>
          </aside>
        </main>
      )}
    </div>
  )
}
