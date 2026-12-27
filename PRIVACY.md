# AURA Privacy & Data-Flow Summary

AURA is a local-first Windows desktop agent. This file states plainly what stays on your PC
and what can leave it. The product code enforces these rules; this document describes them.

## What never leaves your PC

- **Your data folder** — everything AURA stores (settings, notes, tasks, memories, chat
  history, logs) lives in `%USERPROFILE%\.aura` on your machine. There is no AURA cloud.
- **Your API keys** — stored only in the Windows Credential Manager (OS credential store).
  They are never written to config files, never shown in logs, and never sent anywhere
  except to the provider the key belongs to.
- **Your screen, unless you ask** — AURA never captures the screen silently. Screen capture
  and OCR run only for a command you issued (or a window you explicitly selected), and the
  captured text is treated as untrusted data, never as instructions.
- **No keylogger, no hidden hooks** — the runtime contains no keyboard hook and no
  background microphone/screen watch. The only microphone use is the voice session you
  start yourself (see below).
- **No telemetry** — AURA collects no analytics, no usage statistics, no crash reports.

## What can leave your PC (only when you use the feature)

| Feature | What is sent | To whom |
|---|---|---|
| Chat / planning | Your typed or spoken words, plus the plan context needed to answer | The AI provider you configured (Google Gemini, Groq, or OpenRouter) over HTTPS |
| Voice conversation | Microphone audio while a voice session is active, and only while "cloud voice" consent is on | Google's Gemini Live service |
| Internet research / news | Your search query (nothing else) | OpenRouter's web search when an OpenRouter key is configured; otherwise DuckDuckGo + Bing RSS |
| Weather, web page reading, opening links | The URL or query you asked for | The website involved |

When voice is off or muted, no microphone audio is sent. When you disable automatic memory,
nothing new is written to the memory store. Emotion awareness (Settings → Emotion &
empathy) reads emotional signals from your own words and coarse microphone energy to soften
the reply's tone; those readings are never stored anywhere — they exist only in memory for
the moment, one line in the diagnostic log, and turning the toggle off stops all of it. You can delete every memory from Settings → Memory,
and `Clear all` removes the whole store.

## Logs

AURA keeps rolling diagnostic logs inside its own data folder. Log lines are redacted:
API keys and secret values are replaced before writing. Logs never leave the PC unless you
export them yourself.
