# AURA desktop UI (P1)

React + Vite + TypeScript. Bengali UI, English machine text — per the v7 i18n rule.

```bash
npm install
npm run dev        # http://<host>:5180 — bind 0.0.0.0, works in the preview iframe
npm run verify     # typecheck + tests + production build (one command, the one to trust)
```

## What is real and what is not

| Layer | Dev (`npm run dev`) | Shipped app |
|---|---|---|
| Approval card, command center, safe mode | same code | same code |
| Transport | **real runtime** via `devserver.py --http-port 5199` (Vite proxies `/ipc`) | `invoke('ipc_call')` → Rust host → named pipe → Python runtime |
| Fallback | mock (`src/lib/mock.ts`) when no dev runtime is up — chip says `MOCK` | none |
| Rules | **one source**: `runtime/myagent/policy/policy.py` | same |

To get the RUNTIME chip:

```bash
python3 runtime/myagent/api/devserver.py --dir /tmp/aura_dev_work --http-port 5199 &
npm run dev
```

Without it the page still works on the mock. The mock refuses `run_shell`, refuses side effects
authored by untrusted content, expires approvals and rejects a second use — it is a duplicate of
the policy, which is the known cost of a preview that needs no backend. When the dev runtime is
up, the duplication is not in the path: the plan, the gate, the approval mint and the write all
happen in Python, and the evidence panel shows the sha256 the executor computed.

## Live voice (development relay)

The voice panel borrows the supplied AURA reference's interaction pattern (explicit microphone
consent, transcript, mute/stop) but uses **Google Gemini Live API directly**, not Lovable Gateway.
The development server relays raw PCM audio over a same-origin WebSocket at `/api/live`; the key
stays in the server environment and is never sent to browser code or IPC. This conversation-only
voice panel exposes no tools and does **not** execute desktop actions.

Set the existing Gemini provider key in the shell before starting Vite (do not commit it or paste
it into the UI):

```bash
# macOS / Linux
GEMINI_API_KEY=your_key npm run dev

# Windows PowerShell
$env:GEMINI_API_KEY = 'your_key'; npm run dev
```

The development relay reports only whether a key exists; the value is never exposed to the page.
For packaged Tauri, the panel provides password entry and stores the key via the OS credential store;
the Rust host requests a single-use, setup-locked token (with `tools: []`) and gives only that token
to the webview for a direct low-latency Gemini Live WebSocket. The long-lived key does not leave the
native process. Google usage charges and API terms apply. The Tauri native path is implemented but
not yet compiled or live-tested on Windows; do not treat it as release-ready until those checks pass.
`GEMINI_LIVE_MODEL` overrides the dev relay model; the native token currently locks `gemini-3.8-live`.

## Contract

`contracts/ipc.schema.json` (9 ops, envelope `v=7`). `src/lib/ipc.ts` validates every payload
against the same shape before sending, rejects unknown fields, and never renders raw HTML.
