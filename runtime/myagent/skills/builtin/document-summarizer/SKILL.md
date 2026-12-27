---
name: document-summarizer
title: Document Summarizer
description: Read a document (PDF, DOCX or XLSX) and produce a faithful summary, optionally saved as a new .docx file.
version: 1.0.0
category: documents
keywords: [summarize, summary, document, docx, brief, gist]
tools: [read_document, write_document]
license: Proprietary
---

# Document Summarizer

## Purpose
Turn long documents into short, faithful summaries the user can trust:
what it is about, the main points, and the key facts — numbers, dates
and names exactly as written.

## When to use
The user hands over a document and asks for a summary, a brief, the
main points, or a shorter version they can share.

## Instructions
1. Read the document with `read_document`. If the path is unclear,
   search for the file first in the same plan instead of guessing.
2. Summarize only what was actually extracted: topic, main points in
   order, then key facts verbatim. Never invent content, figures or
   conclusions that are not in the text.
3. If extraction returns very little text (e.g. a scanned-image PDF),
   say so plainly and offer a screenshot-based look instead of guessing.
4. If the summary itself came back truncated, say which part of the
   file could not be read.
5. Save the summary with `write_document` (a NEW .docx) only when the
   user asks for a file; otherwise answer in chat.

## Required tools
read_document, write_document

## Output expectations
Summary in the user's language: topic → main points → key facts.
Length follows the request ("one line" stays one line).

## Limitations
- Scanned/image-only documents may extract almost nothing.
- Very long documents are summarized from the extracted text only.

## Examples
- "এই document-টার summary দাও" → read_document → summarize in chat.
- "report-টা পড়ে এক পেজের summary docx বানাও" → read_document → write_document.
