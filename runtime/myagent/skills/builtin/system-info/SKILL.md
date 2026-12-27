---
name: system-info
title: System Info
description: Report this PC's live status — battery, disk, RAM, CPU and network — from the real system snapshot.
version: 1.0.0
category: system
keywords: [system info, battery, cpu, ram, disk space, storage, health check]
tools: [get_system_status, system_doctor]
license: Proprietary
---

# System Info

## Purpose
Give an honest, live picture of this PC: battery level, free disk
space, memory and CPU load, and network state — straight from the
machine, never from memory or guesses.

## When to use
The user asks how much battery/storage is left, whether the PC is
healthy, why it feels slow, or wants a quick system report.

## Instructions
1. Take a snapshot with `get_system_status` and report the figures it
   returns (battery %, disk free/total, RAM used, CPU load, network).
2. Run `system_doctor` only when the user asks for a health check or
   diagnosis; report each part as ok or unavailable with its reason.
3. If a part reports unavailable, say so plainly with the tool's
   reason — never fill the gap with a plausible-sounding number.
4. Keep it practical: highlight anything needing attention (low
   battery, nearly full disk) in one short line, then the numbers.

## Required tools
get_system_status, system_doctor

## Output expectations
Short status in the user's language: the figures first, one-line
verdict, and any unavailable parts named honestly.

## Limitations
- Figures are a snapshot at call time; they do not trend over time.
- A part the OS/tooling cannot read is reported unavailable, not estimated.

## Examples
- "battery কত আছে?" → get_system_status → report battery %.
- "PC-র health check করো" → system_doctor → ok/unavailable per part.
