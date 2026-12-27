---
name: excel-analyst
title: Excel Analyst
description: Inspect an Excel/CSV workbook, answer questions from its cells, and make verified cell edits when asked.
version: 1.0.0
category: documents
keywords: [excel, spreadsheet, xlsx, cells, sheet, table, csv]
tools: [read_document, edit_spreadsheet, write_file]
license: Proprietary
---

# Excel Analyst

## Purpose
Answer questions from a spreadsheet's real cell values and make small,
verified edits — totals, lookups, corrections, new rows — without
ever guessing what is in the file.

## When to use
The user asks about numbers in an .xlsx file, wants a total/average/
maximum computed from a column, or wants cells filled or fixed.

## Instructions
1. Read the workbook first with `read_document` (it supports .xlsx)
   and work only from the values actually returned. If the path is
   unclear, search for the file first in the same plan.
2. For arithmetic, show the calculation from the extracted values
   (which cells, which rows). Never invent missing rows or values.
3. Edit with `edit_spreadsheet`: pass the exact sheet and cell
   addresses ({"B2": 42}). The tool reads back and verifies; report
   what it verified. Formulas are reported unverified — say so.
4. Creates a missing workbook/sheet only when the user asks for a new
   sheet; otherwise edit the file they pointed at.
5. Plain-text exports (CSV-style) may be saved with `write_file` only
   when the user asks for a text file.

## Required tools
read_document, edit_spreadsheet, write_file

## Output expectations
Answers cite sheet + cell/row references. Edits report the cells
changed and the read-back verification result.

## Limitations
- Only .xlsx editing is verified; formulas are not verified by read-back.
- Very large sheets are read capped — say if the answer is partial.

## Examples
- "sales.xlsx-তে মোট কত বিক্রি হয়েছে?" → read_document → sum the column, show cells.
- "Sheet1-এর B2-তে 500 বসাও" → edit_spreadsheet → report verified read-back.
