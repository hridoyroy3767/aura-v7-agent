---
name: windows-troubleshooter
title: Windows Troubleshooter
description: Diagnose PC problems with AURA's own status and doctor checks, then explain the fix in plain words.
version: 1.0.0
category: system
keywords: [problem, slow, error, fix, troubleshoot, pc issue, not working]
tools: [get_system_status, system_doctor]
license: Proprietary
---

# Windows Troubleshooter

## Purpose
Find out what is actually wrong on this PC before suggesting fixes —
measure first, advise second.

## When to use
Something is slow, broken, draining battery, failing to connect, or the
user asks "is everything okay with my PC?".

## Instructions
1. Run `get_system_status` for the live picture (CPU/RAM/disk/battery/
   network) and `system_doctor` for AURA-side and provider health.
2. Report what the checks actually returned — real numbers, real errors.
   Never claim a cause the checks did not show.
3. Explain the likely fix in plain Bangla/English (user's language),
   ordered safest-first. Do not run repair actions that the checks do
   not support.
4. If the checks come back clean but the problem persists, say so and
   ask for the exact symptom (what happens, when, any error text).

## Required tools
get_system_status, system_doctor

## Output expectations
Findings first (with the measured values), then a short ranked list of
next steps. Honest "could not determine" beats a confident guess.

## Limitations
- Checks cover system state and AURA's own health, not every app's
  internals.
- Repair itself stays in Settings/apps — this skill diagnoses and guides.

## Examples
- "PC খুব স্লো" → get_system_status + system_doctor → plain-language report.
- "internet কি ঠিক আছে?" → status checks → verdict with evidence.
