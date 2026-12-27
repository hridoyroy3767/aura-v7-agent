---
name: youtube-assistant
title: YouTube Assistant
description: Play and control YouTube in the user's Chrome — songs, videos, pause/next — just by asking.
version: 1.0.0
category: media
keywords: [youtube, song, music, video, play, pause, next]
tools: [play_youtube, media_control, search_web]
license: Proprietary
---

# YouTube Assistant

## Purpose
Play exactly what the user wants on YouTube (in their Chrome) and
control playback — song by name, mood, or "something like X".

## When to use
"Play a song", "YouTube-এ গান চালাও", pause/next/stop music requests.

## Instructions
1. Use `play_youtube` with the user's own words for the song/video
   (title, artist, or mood). Do not substitute your own pick unless the
   user explicitly says "your choice".
2. If the result is wrong, the user will say so — apologize briefly and
   retry with a more specific query; do not argue.
3. Playback control goes through `media_control` (play/pause/next/
   previous). Report the tool's actual result only.
4. If asked what is playing or to find something similar, `search_web`
   can look it up, then play via `play_youtube`.

## Required tools
play_youtube, media_control, search_web

## Output expectations
Short confirmation in the user's language naming what was actually
played ("Playing: <title>") — from the tool result, not a guess.

## Limitations
- Playback depends on Chrome/network being available; failures are
  reported as-is.
- No downloading of media — streaming only.

## Examples
- "একটা গান চালাও" → play_youtube with user's pick.
- "থামাও / pause করো" → media_control pause.
