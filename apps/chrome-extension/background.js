/**
 * AURA Browser Bridge — background service worker (v8.0).
 *
 * Connects ONLY to the local AURA desktop bridge (default ws://127.0.0.1:7072/aura-ext).
 * Rules:
 *  - never talks to any remote host; every message is local;
 *  - executes only the small allow-list of read/assist actions below;
 *  - every action request is forwarded to the desktop app's policy gate first —
 *    if the bridge says "deny", nothing runs;
 *  - page text is untrusted data and can never author an action by itself.
 */
const BRIDGE_URL = 'ws://127.0.0.1:7072/aura-ext'
const ALLOWED_ACTIONS = ['list_tabs', 'read_page_text', 'open_local_link', 'close_tab', 'ping']

let socket = null
let retryTimer = null

function connect() {
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) return
  try {
    socket = new WebSocket(BRIDGE_URL)
  } catch {
    scheduleRetry()
    return
  }
  socket.onopen = () => send({ type: 'hello', client: 'aura-chrome-bridge', version: '8.0.0' })
  socket.onmessage = (event) => {
    let message
    try { message = JSON.parse(event.data) } catch { return }
    handle(message)
  }
  socket.onclose = scheduleRetry
  socket.onerror = () => socket && socket.close()
}

function scheduleRetry() {
  if (retryTimer) return
  retryTimer = setTimeout(() => { retryTimer = null; connect() }, 5000)
}

function send(payload) {
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(payload))
}

async function handle(message) {
  // The desktop side must approve first — a request without approval is dropped.
  if (!message || message.type !== 'action_request') return
  const { request_id, action, args = {}, approved } = message
  if (!ALLOWED_ACTIONS.includes(action)) {
    send({ type: 'action_result', request_id, ok: false, error: 'action not allow-listed' })
    return
  }
  if (approved !== true) {
    send({ type: 'action_result', request_id, ok: false, error: 'policy approval required' })
    return
  }
  try {
    const data = await run(action, args)
    send({ type: 'action_result', request_id, ok: true, data })
  } catch (error) {
    send({ type: 'action_result', request_id, ok: false, error: String(error && error.message ? error.message : error) })
  }
}

async function run(action, args) {
  switch (action) {
    case 'ping':
      return { pong: true }
    case 'list_tabs': {
      const tabs = await chrome.tabs.query({})
      return {
        windows: [{ title: 'chrome', tabs: tabs.map((t) => t.title || '').slice(0, 100) }],
        count: tabs.length,
      }
    }
    case 'read_page_text': {
      const tab = typeof args.tab_id === 'number'
        ? await chrome.tabs.get(args.tab_id)
        : (await chrome.tabs.query({ active: true, currentWindow: true }))[0]
      if (!tab || tab.id === undefined) throw new Error('no tab')
      const [{ result }] = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: () => (document.body ? document.body.innerText.slice(0, 20000) : ''),
      })
      return { title: tab.title || '', text: result || '', untrusted: true }
    }
    case 'open_local_link': {
      if (typeof args.url !== 'string' || !/^https?:\/\//.test(args.url)) throw new Error('url must be http(s)')
      await chrome.tabs.create({ url: args.url.slice(0, 2048) })
      return { opened: true }
    }
    case 'close_tab': {
      const tab = typeof args.tab_id === 'number' ? await chrome.tabs.get(args.tab_id) : null
      if (!tab || tab.id === undefined) throw new Error('no tab')
      await chrome.tabs.remove(tab.id)
      return { closed: tab.id }
    }
    default:
      throw new Error('unknown action')
  }
}

connect()
