# AURA Third-Party Notices

AURA is built on open-source software. This file lists the main components that ship in the
installed product and their licenses. Each component is the property of its respective
authors and is used under its own license terms.

## Desktop application (webview UI)

| Component | License |
|---|---|
| React, React DOM | MIT |
| Tauri (`@tauri-apps/api`, Tauri 2 + tray-icon, global-shortcut plugins) | Apache-2.0 / MIT |
| Vite, `@vitejs/plugin-react` | MIT |
| TypeScript | Apache-2.0 |
| lucide-react (icons) | ISC |
| mermaid (diagram rendering in the Visual Intelligence Hub) | MIT |
| Inter, JetBrains Mono (bundled via `@fontsource/*`) | OFL-1.1 / Apache-2.0 |

## Desktop application (Rust host)

| Component | License |
|---|---|
| serde, serde_json | MIT / Apache-2.0 |
| uuid, thiserror, zeroize | MIT / Apache-2.0 |
| keyring | MIT / Apache-2.0 |
| reqwest (rustls-tls) | MIT / Apache-2.0 |

## Python agent runtime (bundled)

| Component | License |
|---|---|
| certifi | MPL-2.0 |
| cryptography | Apache-2.0 / BSD |
| jsonschema | MIT |
| psutil | BSD-3-Clause |
| pywinauto, pygetwindow | BSD-3-Clause |
| pycaw, comtypes, winsdk | MIT |
| mss, pillow | MIT-CMU |
| imageio-ffmpeg (optional, for screen recording export) | BSD-2-Clause |
| playwright (optional, for the owned AURA browser) | Apache-2.0 |

## Development / test only (not shipped)

vitest, jsdom, @testing-library/react, @testing-library/dom, @types/* — MIT.
pytest — MIT.

## Services you can connect with your own keys

Google Gemini API, Google Gemini Live, Groq, OpenRouter. These are third-party services with
their own terms; AURA talks to them only when you configure a key and use the feature.

The AURA name, interface design, and product code in this repository are the work of this
project; no third-party product name or branding ships in the installed application.
