/**
 * Plugins, MCP servers and the Chrome bridge (Maya-style extensibility hub).
 *
 * The registry is local configuration: this panel lists what the user
 * registered (plugins/*.py, MCP endpoints, extension bridge URL). Loading and
 * running a plugin goes through the runtime's plugin registry with review —
 * toggling a switch here never executes code by itself.
 */
import { useState, type FormEvent } from 'react'
import './plugins.css'

export interface PluginEntry { id: string; name: string; path: string; enabled: boolean; description: string }
export interface McpServer { id: string; name: string; url: string; enabled: boolean }

export interface PluginsState {
  plugins: PluginEntry[]
  mcpServers: McpServer[]
  bridgeUrl: string
  bridgeEnabled: boolean
}

export const PLUGINS_KEY = 'aura.plugins.v1'
export const DEFAULT_PLUGINS: PluginsState = {
  plugins: [], mcpServers: [], bridgeUrl: 'ws://127.0.0.1:7072/aura-ext', bridgeEnabled: true,
}

export function loadPlugins(): PluginsState {
  try {
    const raw = localStorage.getItem(PLUGINS_KEY)
    if (!raw) return { ...DEFAULT_PLUGINS, plugins: [], mcpServers: [] }
    const parsed = JSON.parse(raw) as Partial<PluginsState>
    return {
      plugins: Array.isArray(parsed.plugins) ? parsed.plugins.slice(0, 100) : [],
      mcpServers: Array.isArray(parsed.mcpServers) ? parsed.mcpServers.slice(0, 50) : [],
      bridgeUrl: typeof parsed.bridgeUrl === 'string' && parsed.bridgeUrl.trim()
        ? parsed.bridgeUrl.slice(0, 120) : DEFAULT_PLUGINS.bridgeUrl,
      bridgeEnabled: parsed.bridgeEnabled !== false,
    }
  } catch {
    return { ...DEFAULT_PLUGINS, plugins: [], mcpServers: [] }
  }
}

export function savePlugins(state: PluginsState): PluginsState {
  const clean: PluginsState = {
    plugins: state.plugins.slice(0, 100),
    mcpServers: state.mcpServers.slice(0, 50),
    bridgeUrl: state.bridgeUrl.slice(0, 120),
    bridgeEnabled: state.bridgeEnabled === true,
  }
  try { localStorage.setItem(PLUGINS_KEY, JSON.stringify(clean)) } catch { /* local only */ }
  return clean
}

const uid = () => `${Date.now().toString(36)}-${Math.random().toString(16).slice(2, 8)}`

type PluginTab = 'python' | 'mcp' | 'chrome'

export default function PluginsPanel() {
  const [state, setState] = useState<PluginsState>(() => loadPlugins())
  const [tab, setTab] = useState<PluginTab>('python')
  const [pluginName, setPluginName] = useState('')
  const [pluginPath, setPluginPath] = useState('')
  const [mcpName, setMcpName] = useState('')
  const [mcpUrl, setMcpUrl] = useState('')

  function commit(next: PluginsState) { setState(savePlugins(next)) }

  function addPlugin(event: FormEvent) {
    event.preventDefault()
    if (!pluginName.trim() || !pluginPath.trim()) return
    commit({
      ...state,
      plugins: [{
        id: uid(), name: pluginName.trim().slice(0, 60), path: pluginPath.trim().slice(0, 200),
        enabled: false, description: 'রিভিউ ছাড়া চালু হবে না',
      }, ...state.plugins],
    })
    setPluginName(''); setPluginPath('')
  }

  function addMcp(event: FormEvent) {
    event.preventDefault()
    if (!mcpName.trim() || !mcpUrl.trim()) return
    commit({
      ...state,
      mcpServers: [{
        id: uid(), name: mcpName.trim().slice(0, 60), url: mcpUrl.trim().slice(0, 200), enabled: false,
      }, ...state.mcpServers],
    })
    setMcpName(''); setMcpUrl('')
  }

  return (
    <section className="plug" aria-labelledby="plug-title">
      <header className="plug-head">
        <div>
          <p className="plug-eyebrow">PLUGINS · MCP · BRIDGE</p>
          <h2 id="plug-title">প্লাগইন গ্যারেজ</h2>
          <p>Python প্লাগইন, MCP সার্ভার ও ক্রোম ব্রিজ — সব কনফিগারেশন এই ডিভাইসে, চালু করার আগে রিভিউ হয়।</p>
        </div>
      </header>

      <div className="plug-tabs" role="tablist" aria-label="প্লাগইন ভিউ">
        <button role="tab" aria-selected={tab === 'python'} className={tab === 'python' ? 'active' : ''} onClick={() => setTab('python')}>🐍 Python প্লাগইন</button>
        <button role="tab" aria-selected={tab === 'mcp'} className={tab === 'mcp' ? 'active' : ''} onClick={() => setTab('mcp')}>🔌 MCP সার্ভার</button>
        <button role="tab" aria-selected={tab === 'chrome'} className={tab === 'chrome' ? 'active' : ''} onClick={() => setTab('chrome')}>🌐 ক্রোম ব্রিজ</button>
      </div>

      {tab === 'python' && (
        <div className="plug-panel" role="tabpanel" aria-label="Python প্লাগইন">
          <form className="plug-form" onSubmit={addPlugin}>
            <input aria-label="প্লাগইনের নাম" placeholder="প্লাগইনের নাম" maxLength={60} value={pluginName} onChange={(e) => setPluginName(e.target.value)} />
            <input aria-label="প্লাগইনের পাথ" placeholder="plugins/my_plugin.py" maxLength={200} value={pluginPath} onChange={(e) => setPluginPath(e.target.value)} />
            <button className="btn primary" type="submit" disabled={!pluginName.trim() || !pluginPath.trim()}>রেজিস্টার করো</button>
          </form>
          <p className="plug-note">
            প্লাগইন হলো <code>plugins/</code> ফোল্ডারের .py ফাইল — প্রতিটিতে একটি <code>PLUGIN</code> manifest
            থাকতে হবে। চালু (enable) করলে runtime সেটি রিভিউ করে লোড করে; অটো-রান হয় না।
          </p>
          {state.plugins.length === 0 ? <p className="plug-empty">এখনো কোনো প্লাগইন রেজিস্টার করা হয়নি।</p> : (
            <ul className="plug-list">
              {state.plugins.map((plugin) => (
                <li key={plugin.id}>
                  <b>{plugin.name}</b>
                  <code>{plugin.path}</code>
                  <label className="plug-toggle">
                    <input type="checkbox" checked={plugin.enabled} onChange={(e) => commit({
                      ...state,
                      plugins: state.plugins.map((p) => (p.id === plugin.id ? { ...p, enabled: e.target.checked } : p)),
                    })} />
                    <span>চালু</span>
                  </label>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {tab === 'mcp' && (
        <div className="plug-panel" role="tabpanel" aria-label="MCP সার্ভার">
          <form className="plug-form" onSubmit={addMcp}>
            <input aria-label="MCP সার্ভারের নাম" placeholder="সার্ভারের নাম" maxLength={60} value={mcpName} onChange={(e) => setMcpName(e.target.value)} />
            <input aria-label="MCP সার্ভারের URL" placeholder="http://127.0.0.1:8080" maxLength={200} value={mcpUrl} onChange={(e) => setMcpUrl(e.target.value)} />
            <button className="btn primary" type="submit" disabled={!mcpName.trim() || !mcpUrl.trim()}>সার্ভার যোগ করো</button>
          </form>
          <p className="plug-note">
            MCP (Model Context Protocol) সার্ভার যোগ করলে সেখানের টুল এজেন্টের কাজে আসে —
            তবে প্রতিটি টুল আগের মতোই policy gate দিয়ে যায়।
          </p>
          {state.mcpServers.length === 0 ? <p className="plug-empty">কোনো MCP সার্ভার যোগ করা হয়নি।</p> : (
            <ul className="plug-list">
              {state.mcpServers.map((server) => (
                <li key={server.id}>
                  <b>{server.name}</b>
                  <code>{server.url}</code>
                  <label className="plug-toggle">
                    <input type="checkbox" checked={server.enabled} onChange={(e) => commit({
                      ...state,
                      mcpServers: state.mcpServers.map((s) => (s.id === server.id ? { ...s, enabled: e.target.checked } : s)),
                    })} />
                    <span>চালু</span>
                  </label>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {tab === 'chrome' && (
        <div className="plug-panel" role="tabpanel" aria-label="ক্রোম ব্রিজ">
          <h3>Chrome এক্সটেনশন ব্রিজ</h3>
          <p className="plug-note">
            <code>apps/chrome-extension/</code> ফোল্ডারের এক্সটেনশনটি ক্রোমে লোড করো (Developer mode →
            Load unpacked)। এটি লোকাল WebSocket ব্রিজে যুক্ত হয়ে ব্রাউজারের ভেতরের কাজ (ট্যাব পড়া,
            লিংক খোলা) করতে দেয় — সব কাজ policy approval-এর মধ্য দিয়েই যায়।
          </p>
          <label className="plug-field">
            <span>ব্রিজ URL</span>
            <input value={state.bridgeUrl} maxLength={120} onChange={(e) => commit(savePlugins({ ...state, bridgeUrl: e.target.value }))} />
          </label>
          <label className="plug-toggle wide">
            <input type="checkbox" checked={state.bridgeEnabled}
              onChange={(e) => commit(savePlugins({ ...state, bridgeEnabled: e.target.checked }))} />
            <span>ব্রিজ সার্ভার চালু (desktop host-এ)</span>
          </label>
          <ul className="plug-checklist">
            <li>এক্সটেনশন কেবল 127.0.0.1-এর ব্রিজে কথা বলে — ইন্টারনেটে কিছু পাঠায় না</li>
            <li>প্রতিটি অ্যাকশনের ট্রান্সক্রিপ্ট policy log-এ থাকে</li>
            <li>ব্রিজ বন্ধ করলে এক্সটেনশন নিজে থেকে কিছু করতে পারে না</li>
          </ul>
        </div>
      )}
    </section>
  )
}
