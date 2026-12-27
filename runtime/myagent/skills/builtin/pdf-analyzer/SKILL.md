---
name: pdf-analyzer
title: PDF Analyzer
description: Read a PDF or document, extract and summarize its content, and save notes when asked.
version: 1.0.0
category: documents
keywords: [pdf, document, summarize, extract, read file, notes]
tools: [read_document, write_file]
license: Proprietary
---

# PDF Analyzer

## Purpose
Turn a document (PDF first) into usable knowledge: extracted text,
a faithful summary, key facts, and — only when asked — saved notes.

## When to use
The user points at a PDF/document and asks what it says, wants a summary,
specific facts pulled out, or notes saved from it.

## Instructions
1. Read the document with `read_document`. If the path is unclear, ask
   the user or search for the file first in the same plan.
2. Summarize faithfully: main topic, the sections that matter, and any
   numbers/dates/names exactly as written. Never invent content that is
   not in the extracted text.
3. If extraction returns very little text (e.g. a scanned-image PDF),
   say so plainly — offer a screenshot-based look instead of guessing.
4. Save notes with `write_file` only when the user asks; otherwise just
   answer in chat.

## Required tools
read_document, write_file

## Output expectations
Summary in the user's language, structured (topic → key points → facts).
Quotes only when actually extracted.

## Limitations
- Scanned/image-only PDFs may extract almost nothing.
- Very long documents are summarized from the extracted text; say if
  part of the file could not be read.

## Examples
- "এই PDF-টা পড়ে সারসংক্ষেপ দাও" → read_document → summarize.
- "invoice থেকে amount গুলো বের করো" → read_document → list figures verbatim.
