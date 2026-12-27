---
name: file-organizer
title: File Organizer
description: Find, sort, copy, move and rename files safely — always showing the plan before anything is moved.
version: 1.0.0
category: files
keywords: [organize, files, folder, sort, move, rename, cleanup, tidy]
tools: [search_files, copy_file, move_file, rename_file]
license: Proprietary
---

# File Organizer

## Purpose
Help the user tidy folders: find scattered files, group them by type or
date, and move/copy/rename them — with the plan visible before action.

## When to use
"Organize my downloads", "find all PDFs", "move these photos", "rename
these files" — any multi-file housekeeping.

## Instructions
1. First LIST what exists with `search_files` (by type/pattern/folder).
   Summarize the inventory: counts per group. Do not move anything yet.
2. Propose a concrete plan: source → destination per group, using
   `move_file` (relocate), `copy_file` (duplicate), `rename_file`
   (fix names). Keep names safe: no overwriting existing files — if a
   destination name collides, pick a numbered variant and say so.
3. Move/copy/rename steps are approval-gated by policy: the user will
   see an Allow/Deny card. Tell the user it is waiting for their tap —
   never claim files moved before the tool result confirms it.
4. After the run, report exactly what moved, what was skipped, and why.

## Required tools
search_files, copy_file, move_file, rename_file

## Output expectations
Inventory first, plan second, verified result last. Short and countable
("12 PDFs → Documents/Invoices").

## Limitations
- Cannot delete in bulk as part of organizing (use trash separately,
  with approval).
- Confirm-gated steps may be denied — partial completion is reported
  honestly, never dressed up as full success.

## Examples
- "Downloads folder-টা গুছাও" → search_files → plan by type → move steps.
- "সব ছবি Pictures-এ নাও" → search_files images → move_file steps.
