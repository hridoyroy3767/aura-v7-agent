#!/usr/bin/env python3
"""Generate machine contracts from the AURA v7 HTML export (AURA_v7_model.json).

This is the first real step of P0: turn the human-readable build contract into
files a compiler and a test suite can hold you to. Run it again after any change
to the model — the generated files are never edited by hand.
"""
import json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent
MODEL = ROOT / 'aura_model.json'
OUT = ROOT.parent / 'contracts'

# policy derived from risk class — one place, no per-verb exceptions
POLICY = {
    'R0': dict(verdict='ALLOW',    approval=False, timeout_s=5,  idempotent=True,  scope='read'),
    'R1': dict(verdict='ALLOW',    approval=False, timeout_s=10, idempotent=False, scope='local-reversible'),
    'R2': dict(verdict='CONFIRM',  approval=True,  timeout_s=15, idempotent=False, scope='local-modify'),
    'R3': dict(verdict='CONFIRM',  approval=True,  timeout_s=30, idempotent=False, scope='local-destructive'),
    'R4': dict(verdict='CONFIRM',  approval=True,  timeout_s=20, idempotent=False, scope='external'),
    'R5': dict(verdict='DENY',     approval=False, timeout_s=0,  idempotent=False, scope='none'),
}


# English normalisation for the prose fields copied from the v7 model export. The
# export itself stays untouched (it is the user's own reference input); the shipped
# contract carries English only. Keyed by verb name so this file stays free of any
# non-English text.
PROSE_EN = {
    'open_url': {'args': "url: http|https (10..2048) — always opens in the system default browser (the user's own Chrome)"},
    'read_page': {'args': 'url: http|https page address to fetch and read',
                'returns': 'text (untrusted) — fetched from the URL'},
    'record_screen': {'args': 'seconds: how long to record (2..10)',
                      'returns': 'saved video path (mp4; GIF if unavailable) + frames'},
    'explain_screenshot': {
        'args': 'path?: .png under AURA_HOME (omit = take a screenshot now and explain it)',
        'returns': "AI description in the user's language + file path (labelled AI-generated)",
    },
    'open_windows_settings': {'args': 'section?: bluetooth|wifi|display|sound|personalization|windows_update|network|apps|privacy (optional — empty = Settings home)'},
    # v13.22.2 — the page showed stale model prose for these: the approval token
    # is gone (v13.14.2) and two args strings were not human-readable at all.
    'submit_form': {'args': 'form_id: the filled form to submit'},
    'send_message': {'args': 'draft_id: the saved draft to send'},
    'system_doctor': {'args': 'none',
                      'returns': 'health of each part of this PC — ok, or unavailable with the honest reason'},
    'recall_memory': {'args': 'query: what to look for in saved memories (2..200 chars); limit?: how many, 1..10',
                      'returns': 'saved memories matching your words'},
}

# ── v13.0 verbs added on top of the v7 model export ──────────────────────────
# The model export (agent/aura_model.json, moved from review_assets in
# v13.25.8) is the user's own reference input and is never edited; new capabilities are appended here, in English, same shape as a model
# tool entry. Screen control by vision: look at the screen, find what the user
# described, act on it (R2 — the human approves exactly what will run).
EXTRA_VERBS = [
    {"verb": "screen_click", "cls": "R2",
     "args": "target: what to click, in the user's own words (1..200 chars)",
     "returns": "clicked: x/y + the label the vision model found",
     "why": "see the screen and click what is actually there — found=false fails loudly"},
    # v13.26.26 — field report: "chrome double click korte pare na" — there was
    # no double-click verb; two screen_clicks a second apart are two singles.
    {"verb": "double_click", "cls": "R2",
     "args": "target: what to double-click, in the user's own words (1..200 chars)",
     "returns": "double-clicked: x/y + the label the vision model found",
     "why": "one vision locate, two rapid clicks — a real OS double-click (open/rename)"},
    # v13.26.26 — field report: "chrome e new tab khulte pare na" — no new-tab
    # verb existed (browser_key had no new_tab action); Ctrl+T with the same
    # focus + tab-count read-back _close_browser_tab already proved.
    {"verb": "new_browser_tab", "cls": "R2",
     "args": "window?: the browser window title (default Chrome)",
     "returns": "window + keys_sent + tab counts before/after (opened verified when countable)",
     "why": "Ctrl+T in the user's Chrome; honest read-back, never a guessed tab"},
    {"verb": "screen_type", "cls": "R2",
     "args": "text: what to type (1..500); target?: where to type (clicked first)",
     "returns": "typed: character count + whether the target was clicked first",
     "why": "type into the focused control, or into a vision-located target"},
    # v13.12 — the Computer Use Engine (the user's spec): one loop, five verbs.
    {"verb": "open_folder", "cls": "R1",
     "args": "path: a known folder name (downloads/documents/desktop/pictures/music/videos) or an existing directory (1..260)",
     "returns": "opened + the real path/pid + foreground=true only when Windows VERIFIED the folder window in front, else foreground=false with the honest blocked reason; never claim in-front unless foreground=true",
     "why": "spec §5F: open File Explorer AT a location ('Open Downloads') and actually show the window"},
    {"verb": "capture_screen", "cls": "R1",
     "args": "none",
     "returns": "captured + path/width/height/bytes of the screenshot",
     "why": "step 1 of the loop: a real picture of the current Windows screen"},
    {"verb": "analyze_screen", "cls": "R1",
     "args": "window?: title substring (default: the foreground window)",
     "returns": "text (local OCR) + elements + numbered `marks` overlay on the screenshot + checks",
     "why": "step 2: read the screen's text and UI structure locally — pixels never leave the machine"},
    {"verb": "set_window_state", "cls": "R2",
     "args": "window?: title substring — omit it (or say 'this window') for the window currently in front; state: minimized | maximized | restored",
     "returns": "window + state_before + state_after (read back from Windows itself)",
     "why": "put a window exactly where the user said — minimize/maximize/restore by name or the current window, verified"},
    {"verb": "find_ui_element", "cls": "R1",
     "args": "name: exact accessible element name (1..120); window?: title substring; control_type?",
     "returns": "found + the UIA rectangle/label, or found=false with the honest reason",
     "why": "step 3: locate one named element read-only — no coordinates are ever guessed"},
    {"verb": "click_ui_element", "cls": "R1",
     "args": "name: exact element name from find_ui_element/analyze_screen (1..120); window?; control_type?",
     "returns": "clicked + method (uia rect / vision fallback) + the real x/y used",
     "why": "step 4: the executable click — UIA rectangle first, vision ladder second; runs directly "
            "because the user asked for THIS click (their directive 2026-12-24: no approval card)"},
    {"verb": "verify_action", "cls": "R1",
     "args": "expect_text?: OCR text that must now show (1..160); expect_element?: UIA name that must now exist; expect_gone?: thing that must no longer show; window?",
     "returns": "checked + verified + the reason (never a pass when a needed backend is missing)",
     "why": "step 5: re-read the screen after acting; the reason names the cause so the planner can retry"},
    # v13.15 — the user's "add all 14" round (2026-12-25): everyday verbs the
    # existing backends already support. Same shape as the entries above.
    {"verb": "search_files", "cls": "R0",
     "args": "query: name text to look for (1..120); max_results?: 1..50",
     "returns": "matches[] (path, is_dir, size) inside the user's allowed folders",
     "why": "find a file or folder by (part of) its name"},
    {"verb": "get_clipboard", "cls": "R0",
     "args": "none",
     "returns": "text currently on the clipboard",
     "why": "read what the user just copied"},
    {"verb": "set_clipboard", "cls": "R1",
     "args": "text: what to put on the clipboard (1..10000 chars)",
     "returns": "characters placed on the clipboard",
     "why": "put text where the user can paste it"},
    {"verb": "list_windows", "cls": "R0",
     "args": "none",
     "returns": "windows[] (title, class, pid, visible) + count",
     "why": "see which windows are actually open"},
    {"verb": "lock_pc", "cls": "R1",
     "args": "none",
     "returns": "locked: whether Windows accepted the lock",
     "why": "lock the PC in one word"},
    {"verb": "calculate", "cls": "R0",
     "args": "expression: arithmetic only, e.g. 45*12 or (3+4)/2 (1..200 chars)",
     "returns": "result (number)",
     "why": "exact arithmetic, offline, nothing else can run inside it"},
    {"verb": "set_reminder", "cls": "R1",
     "args": "text: what to remind (1..200); in_minutes?: minutes from now (1..43200); at?: HH:MM local time",
     "returns": "id + the due time it was set for",
     "why": "remind later; surfaces on the user's next interaction once due (no background ticker)"},
    {"verb": "read_image_file", "cls": "R2",
     "args": "path: image file inside the allowed folders; question?: what to ask about it",
     "returns": "AI description + all readable text in the image (labelled AI-generated)",
     "why": "read a photo of a page or bill — 'এই ছবিটা পড়ো'"},
    {"verb": "rename_file", "cls": "R2",
     "args": "path: file or folder to rename; new_name: the new name only (no path)",
     "returns": "from + to + bytes",
     "why": "rename inside the allowed folders; refuses to overwrite"},
    {"verb": "copy_file", "cls": "R2",
     "args": "path: source file; dest: destination path or an existing folder",
     "returns": "from + to + bytes + sha256",
     "why": "copy a file; refuses to overwrite"},
    {"verb": "move_file", "cls": "R2",
     "args": "path: source file or folder; dest: destination path or an existing folder",
     "returns": "from + to + bytes",
     "why": "move a file or folder; refuses to overwrite"},
    {"verb": "zip_folder", "cls": "R2",
     "args": "path: folder to archive; dest?: zip path (default: <folder>.zip beside it)",
     "returns": "archive path + bytes + file count",
     "why": "zip a folder; refuses to overwrite an existing archive"},
    {"verb": "unzip_archive", "cls": "R2",
     "args": "path: .zip file; dest?: folder to extract into (default: beside the archive)",
     "returns": "archive + destination + file count",
     "why": "extract a zip; entries escaping the destination are refused"},
    {"verb": "read_document", "cls": "R0",
     "args": "path: .pdf, .docx or .xlsx file inside the allowed folders",
     "returns": "format + extracted text (capped, with a truncated flag)",
     "why": "read a document's text — 'report.pdf-টা পড়ে বলো'"},
    {"verb": "write_document", "cls": "R2",
     "args": "path: NEW .docx inside the allowed folders; title?; paragraphs: 1..200 lines of text",
     "returns": "path + created + verified (re-opened and read back)",
     "why": "create a Word file through its native API (hybrid GUI+API step 1) — no GUI typing"},
    {"verb": "edit_spreadsheet", "cls": "R2",
     "args": "path: .xlsx inside the allowed folders (created when missing); sheet?: name (created when missing); cells: {address: value} like {\"A1\": \"Name\", \"B2\": 42}",
     "returns": "path + sheet + cells_set + verified (read back; formulas reported unverified)",
     "why": "set Excel cells through its native API (hybrid GUI+API step 1) — no GUI clicking"},
    {"verb": "office_status", "cls": "R1",
     "args": "(no arguments)",
     "returns": "word/excel running flags + open document/workbook names (closed app = running:false, a fact not an error)",
     "why": "see which Office apps are open before driving them live (hybrid GUI+API step 2)"},
    {"verb": "office_insert_text", "cls": "R2",
     "args": "text: 1..5000 chars to type at the cursor of the open Word document",
     "returns": "document + inserted_chars + verified (length delta read back)",
     "why": "write into the document the user already has open, through Word itself (hybrid step 2)"},
    {"verb": "office_set_cell", "cls": "R2",
     "args": "address: A1-style cell (e.g. B3); value: string/number/boolean; sheet?: sheet name (default: the active sheet)",
     "returns": "workbook + sheet + address + value_set + verified (read back)",
     "why": "set a cell in the open Excel workbook, through Excel itself (hybrid step 2)"},
    {"verb": "list_app_recipes", "cls": "R0",
     "args": "(no arguments)",
     "returns": "count + recipes (app, goal, step verbs, success_count, last_used)",
     "why": "show what successful multi-step runs AURA remembers per app/goal (recipe memory)"},
    {"verb": "forget_recipe", "cls": "R1",
     "args": "app?: app/window name; goal?: the remembered goal text (at least one)",
     "returns": "forgotten (rows deleted)",
     "why": "forget remembered recipes — the user's memory is theirs to erase"},
    {"verb": "search_browser", "cls": "R1",
     "args": "query: what to search for (2..300 chars)",
     "returns": "the Google search url + shell_accepted + activation verdict",
     "why": "search the web in the user's own Chrome (system browser, like open_url)"},
    {"verb": "browser_key", "cls": "R1",
     "args": "action: back | forward | reload",
     "returns": "window + action + keys sent",
     "why": "drive the open browser window — 'পেজটা refresh করো'"},
    {"verb": "play_media", "cls": "R1",
     "args": "path: a media file, or a folder (its first media file plays)",
     "returns": "path opened with the default player",
     "why": "play a local song or video — 'আমার গানের ফোল্ডার থেকে বাজাও'"},
    # v13.22.2 — the last piece of the "all 14" round: Recycle Bin + timed
    # shutdown. Deliberately CHAT-ONLY (never declared for voice): a
    # misheard word must not empty the recycle bin or power off the PC.
    {"verb": "empty_recycle_bin", "cls": "R2",
     "args": "none",
     "returns": "emptied: whether Windows accepted, + the flags used",
     "why": "permanently empty the Recycle Bin (what 'trash' only stages)"},
    {"verb": "shutdown_pc", "cls": "R2",
     "args": "in_minutes: minutes from now before power-off (1..1440)",
     "returns": "in_minutes + seconds + accepted (shutdown.exe exit status)",
     "why": "timed power-off with a grace window — cancel any time with cancel_shutdown"},
    {"verb": "cancel_shutdown", "cls": "R1",
     "args": "none",
     "returns": "cancelled: whether Windows accepted the abort",
     "why": "call off a scheduled shutdown"},
    # v13.26.31 — CDP Phase B (launch-with-consent): the user's OWN Chrome,
    # loopback debugging port, separate AURA profile (Chrome 136+ ignores
    # the debugging switches on the default profile). Launch happens ONLY
    # because the user asked for browser work AURA must drive directly
    # (rendered reads, live forms) — it is not a bundled/managed browser and
    # the user's real profile/windows are never touched.
    {"verb": "open_cdp_chrome", "cls": "R1",
     "args": "url?: an http(s) page to open in the debugging Chrome after launch (1..2048)",
     "returns": "launched/already_attached + port + profile_dir + pid when launched + browser version — the debugging Chrome uses a SEPARATE AURA profile (no user logins); your own Chrome is untouched",
     "why": "open Chrome with loopback debugging so AURA can read rendered pages and fill/submit forms directly"},
    # v13.26.31 — MCP resources through the agent: list what a connected MCP
    # server exposes, then read one. Dynamic mcp__<server>__<tool> verbs
    # cover tools; this static R0 verb covers resources (no uri = list).
    {"verb": "mcp_resource", "cls": "R0",
     "args": "server: MCP server name or id (must be connected); uri?: resource uri to read — omit to LIST the server's resources",
     "returns": "server + mode (list|read) + resources[{uri,name,description,mimeType}] or contents — bounded, honest when disconnected",
     "why": "read an MCP server's exposed resources (mail folder, database table dump, document) the user connected in MCP Manager"},
]


def prose(verb, field, value):
    override = PROSE_EN.get(verb, {}).get(field)
    return override if override is not None else value


# ── typed arguments (P0 deliverable: the contract's prose, made machine-checkable) ──
# Design rules applied here, all from the v7 contract:
#   * unknown keys are rejected (additionalProperties: false) — a field that is ignored is a bug
#   * every string has a bound — no verb takes an unbounded blob except write_file's content
#   * ids are opaque and non-empty; they are never interpreted as instructions
WIN = {'type': 'string', 'minLength': 1, 'maxLength': 120,
       'description': 'window title substring, exactly as the OS reports it'}
CTRL = {'type': 'string', 'enum': ['button', 'edit', 'checkbox', 'radio', 'combobox', 'listitem', 'menuitem', 'tab', 'link'],
        'description': 'UI Automation control type — never a pixel coordinate'}

ARGS = {
    'read_file': dict(required=['path'], properties={'path': {'type': 'string', 'minLength': 1, 'maxLength': 260}}),
    'media_control': dict(required=['action'], properties={
        'action': {'type': 'string', 'enum': ['play_pause', 'next', 'previous', 'stop']}}),
    'close_browser_tab': dict(required=['tab'], properties={
        'tab': {'type': 'string', 'minLength': 1, 'maxLength': 200,
                'description': "the tab to close (title substring)"}}),
    'switch_browser_tab': dict(required=['window'], properties={
        'window': {'type': 'string', 'minLength': 1, 'maxLength': 120,
                   'description': "a system browser window title (your Chrome window)"},
        'direction': {'type': 'string', 'enum': ['next', 'previous']}}),
    'remember_memory': dict(required=['text'], properties={
        'text': {'type': 'string', 'minLength': 1, 'maxLength': 400,
                 'description': 'exactly what the user asked to remember'},
        'kind': {'type': 'string', 'enum': ['fact', 'preference', 'goal', 'constraint']}}),
    'forget_memory': dict(required=['query'], properties={
        'query': {'type': 'string', 'minLength': 1, 'maxLength': 200,
                  'description': 'the memory to forget; only a single unambiguous match is forgotten'}}),
    'list_wifi_networks': dict(required=[], properties={}),
    'connect_wifi': dict(required=['ssid'], properties={
        'ssid': {'type': 'string', 'minLength': 1, 'maxLength': 32,
                 'description': 'a SAVED Windows Wi-Fi profile name; passwords are never accepted here'}}),
    'write_file': dict(required=['path', 'content'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 260},
        'content': {'type': 'string', 'maxLength': 40000},
        'expect_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$',
                          'description': 'optimistic concurrency: refuse to overwrite if the file changed'}}),
    'trash': dict(required=['path'], properties={'path': {'type': 'string', 'minLength': 1, 'maxLength': 260}}),
    'open_app': dict(required=['exe_id'], properties={
        'exe_id': {'type': 'string', 'pattern': '^[a-z0-9][a-z0-9._-]{1,60}$',
                   'description': 'allow-list key (e.g. "notepad"), not a raw command line'},
        'profile': {'type': 'string', 'minLength': 1, 'maxLength': 80,
                    'description': 'browser profile name as the user sees it (e.g. '
                                   '"Hridoy Roy") — chrome/edge/firefox only; resolved '
                                   "against the browser's own Local State, never guessed"}}),
    # v7.1 TEST 2: open a website — http/https only, validated again in the
    # handler before anything launches. v13.14 (user directive 2026-12-25):
    # the managed/AURA-own-browser path is REMOVED — open_url always opens in
    # the SYSTEM browser (the user's own default Chrome). No `managed` arg.
    # v13.26.31 — CDP Phase B: optional http(s) start page; the handler
    # re-validates the scheme before anything launches.
    'open_cdp_chrome': dict(required=[], properties={
        'url': {'type': 'string', 'minLength': 10, 'maxLength': 2048,
                'description': 'optional http/https page to open after launch'}}),
    'mcp_resource': dict(required=['server'], properties={
        'server': {'type': 'string', 'minLength': 1, 'maxLength': 80,
                   'description': 'connected MCP server name or id (MCP Manager)'},
        'uri': {'type': 'string', 'minLength': 1, 'maxLength': 2048,
                'description': 'resource uri to read; omit to list resources'}}),
    'open_url': dict(required=['url'], properties={
        'url': {'type': 'string', 'minLength': 10, 'maxLength': 2048,
                'description': 'http/https url, e.g. https://www.youtube.com'}}),
    # v13.11 — the schema used to fall through to the "prohibited verb" default
    # (maxProperties 0) while the prose promised path?: — an honest typed schema
    # for the screen-observation verb the user relies on.
    'explain_screenshot': dict(required=[], properties={
        'path': {'type': 'string', 'minLength': 10, 'maxLength': 260,
                 'description': 'optional .png under AURA_HOME (omit = capture '
                                'the screen now and explain what is visible)'}}),
    # v13.0 — vision-based screen control (R2, the gate shows the exact target).
    'screen_click': dict(required=['target'], properties={
        'target': {'type': 'string', 'minLength': 1, 'maxLength': 200,
                    'description': "what to click, in the user's own words"}}),
    'double_click': dict(required=['target'], properties={
        'target': {'type': 'string', 'minLength': 1, 'maxLength': 200,
                    'description': "what to double-click, in the user's own words"}}),
    'new_browser_tab': dict(required=[], properties={
        'window': {**WIN, 'description': 'the browser window to open the tab in (default Chrome)'}}),
    'screen_type': dict(required=['text'], properties={
        'text': {'type': 'string', 'minLength': 1, 'maxLength': 500,
                  'description': 'the text to type'},
        'target': {'type': 'string', 'minLength': 1, 'maxLength': 200,
                    'description': 'optional: where to type (clicked first, found by vision)'}}),
    'click_element': dict(required=['window', 'name'], properties={'window': WIN, 'name': {**WIN, 'description': 'accessible name of the element'}, 'control_type': CTRL}),
    # v13.12 — the Computer Use Engine's five verbs (capture → verify).
    'open_folder': dict(required=['path'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 260,
                 'description': "known folder name (downloads, documents, desktop, pictures, "
                                "music, videos) or an existing absolute directory"}}),
    'capture_screen': dict(required=[], properties={}),
    'analyze_screen': dict(required=[], properties={'window': WIN}),
    'find_ui_element': dict(required=['name'], properties={
        'name': {'type': 'string', 'minLength': 1, 'maxLength': 120,
                 'description': 'the accessible name of the element to find'},
        'window': WIN, 'control_type': CTRL}),
    'click_ui_element': dict(required=['name'], properties={
        'name': {'type': 'string', 'minLength': 1, 'maxLength': 120,
                 'description': "the exact element name from find_ui_element/analyze_screen — never coordinates"},
        'window': WIN, 'control_type': CTRL}),
    'verify_action': dict(required=[], properties={
        'expect_text': {'type': 'string', 'minLength': 1, 'maxLength': 160,
                        'description': 'OCR: this text must now be on screen'},
        'expect_element': {'type': 'string', 'minLength': 1, 'maxLength': 120,
                           'description': 'UIA: this element must now exist'},
        'expect_gone': {'type': 'string', 'minLength': 1, 'maxLength': 120,
                        'description': 'neither OCR nor UIA may still show this'},
        'window': WIN}),
    'set_value': dict(required=['window', 'name', 'text'], properties={
        'window': WIN, 'name': WIN, 'text': {'type': 'string', 'maxLength': 4000}}),
    'read_page': dict(required=['url'], properties={
        'url': {'type': 'string', 'maxLength': 2048, 'pattern': '^https?://',
                'description': 'returned text is untrusted: it can never author an action'}}),
    'fill_form': dict(required=['selector', 'values'], properties={
        'selector': {'type': 'string', 'minLength': 1, 'maxLength': 500},
        'values': {'type': 'object', 'maxProperties': 40,
                   'additionalProperties': {'type': 'string', 'maxLength': 2000}}}),
    'submit_form': dict(required=['form_id'], properties={
        'form_id': {'type': 'string', 'minLength': 1, 'maxLength': 120}}),
    'draft_message': dict(required=['channel', 'target', 'body'], properties={
        'channel': {'type': 'string',
                    'enum': ['mail', 'whatsapp', 'telegram', 'sms', 'messenger']},
        'target': {'type': 'string', 'minLength': 1, 'maxLength': 254},
        'body': {'type': 'string', 'minLength': 1, 'maxLength': 8000}}),
    'send_message': dict(required=['draft_id'], properties={
        'draft_id': {'type': 'string', 'minLength': 1, 'maxLength': 80}}),
    'set_volume': dict(required=['level'], properties={'level': {'type': 'integer', 'minimum': 0, 'maximum': 100}}),
    # v9.9 — screen brightness ("britness kamao" must never need the cloud model).
    # Exactly one of level (absolute 0..100) or delta (relative, never 0).
    'set_brightness': dict(required=[], properties={
        'level': {'type': 'integer', 'minimum': 0, 'maximum': 100,
                  'description': 'absolute brightness percent 0..100'},
        'delta': {'type': 'integer', 'minimum': -100, 'maximum': 100, 'not': {'const': 0},
                  'description': 'relative change; negative = dimmer, positive = brighter'}}),
    # v7.2 — relative volume ("volume down") and one-shot YouTube play (ADR-028).
    'adjust_volume': dict(required=['delta'], properties={'delta': {
        'type': 'integer', 'minimum': -100, 'maximum': 100, 'not': {'const': 0},
        'description': 'relative change: negative = quieter, positive = louder'}}),
    'play_youtube': dict(required=['query'], properties={
        'query': {'type': 'string', 'minLength': 2, 'maxLength': 120,
                  'description': 'song/video name; the runtime STARTS the top matching video '
                                 'automatically and returns a numbered result list'},
        'index': {'type': 'integer', 'minimum': 1, 'maximum': 8,
                  'description': 'optional 1-based pick from the result list — e.g. 2 when '
                                 'the user says "the second one" (spoken in the user\'s language)'}}),
    'list_browser_tabs': dict(required=[], properties={'window': {
        **WIN, 'description': 'browser window title substring; omit to scan every known browser'}}),
    # v7.3 — live weather, screenshots, short screen recordings (ADR-029).
    'get_weather': dict(required=[], properties={'location': {
        'type': 'string', 'minLength': 1, 'maxLength': 80,
        'description': 'city/area name; omit to auto-detect by IP'}}),
    'take_screenshot': dict(required=[], properties={}),
    'system_doctor': dict(required=[], properties={}),
    'recall_memory': dict(required=['query'], properties={
        'query': {'type': 'string', 'minLength': 2, 'maxLength': 200,
                  "description": "what to look for in the user's saved memories"},
        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 10}}),
    'record_screen': dict(required=['seconds'], properties={'seconds': {
        'type': 'integer', 'minimum': 2, 'maximum': 10,
        'description': 'how long to record in seconds (bounded 2..10)'}}),
    # v13.15 everyday verbs (the user's "add all 14" round)
    'search_files': dict(required=['query'], properties={
        'query': {'type': 'string', 'minLength': 1, 'maxLength': 120},
        'max_results': {'type': 'integer', 'minimum': 1, 'maximum': 50}}),
    'get_clipboard': dict(required=[], properties={}),
    'set_clipboard': dict(required=['text'], properties={
        'text': {'type': 'string', 'minLength': 1, 'maxLength': 10000}}),
    'list_windows': dict(required=[], properties={}),
    'lock_pc': dict(required=[], properties={}),
    'calculate': dict(required=['expression'], properties={
        'expression': {'type': 'string', 'minLength': 1, 'maxLength': 200}}),
    'set_reminder': dict(required=['text'], properties={
        'text': {'type': 'string', 'minLength': 1, 'maxLength': 200},
        'in_minutes': {'type': 'integer', 'minimum': 1, 'maximum': 43200},
        'at': {'type': 'string', 'pattern': '^([01]\\d|2[0-3]):[0-5]\\d$'}}),
    'read_image_file': dict(required=['path'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 500},
        'question': {'type': 'string', 'minLength': 1, 'maxLength': 300}}),
    'rename_file': dict(required=['path', 'new_name'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 500},
        'new_name': {'type': 'string', 'minLength': 1, 'maxLength': 255}}),
    'copy_file': dict(required=['path', 'dest'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 500},
        'dest': {'type': 'string', 'minLength': 1, 'maxLength': 500}}),
    'move_file': dict(required=['path', 'dest'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 500},
        'dest': {'type': 'string', 'minLength': 1, 'maxLength': 500}}),
    'zip_folder': dict(required=['path'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 500},
        'dest': {'type': 'string', 'minLength': 1, 'maxLength': 500}}),
    'unzip_archive': dict(required=['path'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 500},
        'dest': {'type': 'string', 'minLength': 1, 'maxLength': 500}}),
    'read_document': dict(required=['path'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 500}}),
    'write_document': dict(required=['path', 'paragraphs'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 500},
        'title': {'type': 'string', 'minLength': 1, 'maxLength': 200},
        'paragraphs': {'type': 'array', 'minItems': 1, 'maxItems': 200,
                       'items': {'type': 'string', 'minLength': 1, 'maxLength': 5000}}}),
    'edit_spreadsheet': dict(required=['path', 'cells'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 500},
        'sheet': {'type': 'string', 'minLength': 1, 'maxLength': 31},
        'cells': {'type': 'object', 'minProperties': 1, 'maxProperties': 500,
                  'additionalProperties': {'type': ['string', 'number', 'boolean']}}}),
    'office_status': dict(required=[], properties={}),
    'office_insert_text': dict(required=['text'], properties={
        'text': {'type': 'string', 'minLength': 1, 'maxLength': 5000}}),
    'list_app_recipes': dict(required=[], properties={}),
    'forget_recipe': dict(required=[], properties={
        'app': {'type': 'string', 'minLength': 1, 'maxLength': 120},
        'goal': {'type': 'string', 'minLength': 1, 'maxLength': 300}}),
    'office_set_cell': dict(required=['address', 'value'], properties={
        'address': {'type': 'string', 'minLength': 1, 'maxLength': 12,
                    'pattern': '^\\$?[A-Za-z]{1,3}\\$?[0-9]+$'},
        'value': {'type': ['string', 'number', 'boolean']},
        'sheet': {'type': 'string', 'minLength': 1, 'maxLength': 31}}),
    'search_browser': dict(required=['query'], properties={
        'query': {'type': 'string', 'minLength': 2, 'maxLength': 300}}),
    'browser_key': dict(required=['action'], properties={
        'action': {'type': 'string', 'enum': ['back', 'forward', 'reload']}}),
    'play_media': dict(required=['path'], properties={
        'path': {'type': 'string', 'minLength': 1, 'maxLength': 500}}),
    # v13.22.2 — recycle bin + timed shutdown (chat-only by design)
    'empty_recycle_bin': dict(required=[], properties={}),
    'shutdown_pc': dict(required=['in_minutes'], properties={
        'in_minutes': {'type': 'integer', 'minimum': 1, 'maximum': 1440}}),
    'cancel_shutdown': dict(required=[], properties={}),
    # v7.1 — system status, settings navigation, audio read-back (all read-only or reversible).
    'get_volume': dict(required=[], properties={}),
    'set_mute': dict(required=['muted'], properties={'muted': {'type': 'boolean'}}),
    'get_system_status': dict(required=[], properties={}),
    # section is optional: no section = Settings home ("open Settings" without naming a page)
    'open_windows_settings': dict(required=[], properties={'section': {
        'type': 'string',
        'enum': ['bluetooth', 'wifi', 'display', 'sound', 'personalization',
                 'windows_update', 'network', 'apps', 'privacy'],
        'description': 'ms-settings destination; omit to open Settings home. '
                       'The URI map lives in tools/status.py'}}),
    # v7.1 — radio state is a real OS change: R2 (human decides), and Windows may refuse.
    'set_wifi_state': dict(required=['enabled'], properties={'enabled': {'type': 'boolean'}}),
    'set_bluetooth_state': dict(required=['enabled'], properties={'enabled': {'type': 'boolean'}}),
    # v7.1 — live research: results are untrusted evidence, never model truth.
    'search_web': dict(required=['query'], properties={
        'query': {'type': 'string', 'minLength': 2, 'maxLength': 200}}),
    'get_latest_news': dict(required=['topic'], properties={
        'topic': {'type': 'string', 'minLength': 2, 'maxLength': 120}}),
    # v7.1 — contact resolution never guesses: >1 match is reported, not chosen.
    'search_contact': dict(required=['name'], properties={
        'name': {'type': 'string', 'minLength': 1, 'maxLength': 120},
        'platform': {'type': 'string',
                     'enum': ['whatsapp', 'messenger', 'telegram', 'sms', 'mail']}}),
    'capture_window': dict(required=['window', 'session_token'], properties={
        'window': WIN,
        'session_token': {'type': 'string', 'minLength': 32, 'maxLength': 128,
                          'description': 'minted by the broker; a capture without it is refused'}}),
    # Phase 3 — window management + keyboard/mouse (ADR-011: injected backend, fail loudly).
    # Coordinates: click/scroll are pixels from the window's outer top-left; move is screen space
    # (a monitor left of the primary has negative x). Nothing here ever guesses a window.
    'focus_window': dict(required=[], properties={'window': WIN}),
    'move_window': dict(required=['window', 'x', 'y', 'width', 'height'], properties={
        'window': WIN,
        'x': {'type': 'integer', 'minimum': -32768, 'maximum': 32767, 'description': 'screen pixels'},
        'y': {'type': 'integer', 'minimum': -32768, 'maximum': 32767, 'description': 'screen pixels'},
        'width': {'type': 'integer', 'minimum': 1, 'maximum': 32767},
        'height': {'type': 'integer', 'minimum': 1, 'maximum': 32767}}),
    'scroll': dict(required=['window', 'x', 'y', 'amount'], properties={
        'window': WIN,
        'x': {'type': 'integer', 'minimum': 0, 'maximum': 32767},
        'y': {'type': 'integer', 'minimum': 0, 'maximum': 32767},
        'amount': {'type': 'integer', 'minimum': -20, 'maximum': 20, 'not': {'const': 0},
                   'description': 'scroll lines; negative = down'}}),
    'close_window': dict(required=[], properties={'window': WIN}),
    'set_window_state': dict(required=['state'], properties={
        'window': WIN, 'state': {'type': 'string', 'enum': ['minimized', 'maximized', 'restored']}}),
    'type_keys': dict(required=['window', 'keys'], properties={
        'window': WIN,
        'keys': {'type': 'string', 'minLength': 1, 'maxLength': 500,
                 'description': 'pywinauto send_keys syntax: literal text plus {ENTER}-style tokens'}}),
    'click_at': dict(required=['window', 'x', 'y'], properties={
        'window': WIN,
        'x': {'type': 'integer', 'minimum': 0, 'maximum': 32767,
              'description': "pixels from the window's outer top-left corner"},
        'y': {'type': 'integer', 'minimum': 0, 'maximum': 32767,
              'description': "pixels from the window's outer top-left corner"}}),
}

# ── v7.5: the packaged live-voice function declarations (single source) ──────
# The curated set the dev relay proved against Gemini Live. Generated to
# contracts/voice_tools.json (Rust include_str, LOCKED into the one-use token
# setup) and apps/desktop/src/lib/voice-tools.json (TS relay import).
# The rule these must keep (v13.11, updated v13.14.2): the user's spoken or
# typed instruction IS the consent — no verb parks on an Allow/Deny card
# anymore (user directive 2026-12-25), on either path. VOICE_RISK_OK (v13.16) now covers
# names the risk verbs (R2/R3/R4) that may ride the audio path — v13.16:
# every ALLOW verb (see VOICE_RISK_OK); R5/DENY stays out on every path
# by construction; voice_tools() fails loudly on anything else.
VOICE_TOOLS = [
    dict(name="open_app",
         description="Launch an allow-listed Windows app by id (notepad, explorer, calc, mspaint, winword, excel, chrome, edge, firefox, settings, taskmgr).",
         parameters=dict(type="object", properties=dict(exe_id=dict(type="string", description="allow-listed app id, never a path or command")), required=["exe_id"])),
    dict(name="set_volume",
         description="Set the system output volume to a percentage (0-100).",
         parameters=dict(type="object", properties=dict(level=dict(type="integer", minimum=0, maximum=100)), required=["level"])),
    dict(name="set_brightness",
         description="Change the screen brightness: level (0-100 absolute) OR delta (relative, e.g. -20 to lower it). Works on laptop displays; external monitors may not support it — report the honest error.",
         parameters=dict(type="object", properties=dict(
             level=dict(type="integer", minimum=0, maximum=100, description="absolute percent 0-100"),
             delta=dict(type="integer", minimum=-100, maximum=100, description="relative change, negative = dimmer")))),
    dict(name="get_volume",
         description="Read the current system volume and mute state.",
         parameters=dict(type="object", properties={})),
    dict(name="set_mute",
         description="Mute or unmute the system output.",
         parameters=dict(type="object", properties=dict(muted=dict(type="boolean")), required=["muted"])),
    dict(name="adjust_volume",
         description="Raise or lower the system volume by a relative step, e.g. 'volume down' → -20.",
         parameters=dict(type="object", properties=dict(delta=dict(type="integer", minimum=-100, maximum=100, description="negative = quieter, positive = louder")), required=["delta"])),
    dict(name="play_youtube",
         description=("Play a named song/video on YouTube in the user's own default browser (their Chrome): it searches "
                      "and STARTS the top match itself, then returns a numbered result list. "
                      "NEVER open youtube.com yourself for a song, and NEVER tell the user "
                      "to pick/play it themselves — just call this and confirm what started. "
                      "If no exact video matches, the tool opens YouTube's search results in their browser — "
                      "say that honestly instead of claiming a song is playing. "
                      "For follow-ups like 'the second one' (spoken in the user's language), call again with the SAME "
                      "query and index: 2 (the 1-based position in the list you already showed). "
                      "If the result carries error_bn (the search itself failed), READ that plain "
                      "explanation to the user instead of guessing about 'network error' or "
                      "'YouTube configuration'."),
         parameters=dict(type="object", properties=dict(
             query=dict(type="string", description="song or video name, e.g. the title the user spoke"),
             index=dict(type="integer", minimum=1, maximum=8,
                        description="optional 1-based pick from the previous result list")),
             required=["query"])),
    dict(name="scroll",
         description=("Scroll a visible window with the mouse wheel — e.g. 'scroll down' "
                      "→ amount -6. Negative amount scrolls down, positive scrolls up "
                      "(never send 0). x/y are pixels from the window's top-left corner; "
                      "use about 600,400 to scroll the middle of the window."),
         parameters=dict(type="object", properties={
             "window": {"type": "string", "description": "window title substring, e.g. 'chrome' or 'AURA'"},
             "x": {"type": "integer", "minimum": 0, "maximum": 32767, "description": "pixels from the window's left edge"},
             "y": {"type": "integer", "minimum": 0, "maximum": 32767, "description": "pixels from the window's top edge"},
             "amount": {"type": "integer", "minimum": -20, "maximum": 20,
                        "description": "scroll lines; negative = down, never 0"}},
             required=["window", "x", "y", "amount"])),
    dict(name="media_control",
         description="Media keys: play/pause, next, previous, stop — e.g. 'stop the song' → play_pause.",
         parameters=dict(type="object", properties=dict(action=dict(
             type="string", enum=["play_pause", "next", "previous", "stop"],
             description="play_pause toggles playback; next/previous move the track")),
             required=["action"])),
    dict(name="list_browser_tabs",
         description="List the open browser windows and the title of every tab in them (read-only).",
         parameters=dict(type="object", properties=dict(window=dict(type="string", description="optional browser window title substring")))),
    dict(name="system_doctor",
         description="Diagnose which parts of AURA work on this PC and why anything fails (read-only). Use when the user reports a tool failing.",
         parameters=dict(type="object", properties=dict())),
    dict(name="recall_memory",
         description="Search the notes/memories the user saved themselves (read-only). Use when the user asks something personal you should already know, e.g. 'what is my dad\'s name?'. Say the honest result — empty means nothing was saved.",
         parameters=dict(type="object", properties=dict(query=dict(type="string", description="short words to search for, e.g. 'dad' or 'birthday'")), required=["query"])),
    dict(name="get_weather",
         description="Live weather right now for a place (temperature, feels-like, description, humidity, wind). Omit location to auto-detect.",
         parameters=dict(type="object", properties=dict(location=dict(type="string", description="city/area name, e.g. 'Dhaka'")))),
    dict(name="take_screenshot",
         description="Save a screenshot of the user's screen to their own disk (returns the file path).",
         parameters=dict(type="object", properties={})),
    dict(name="get_system_status",
         description="Read battery, disk, RAM, CPU and network status.",
         parameters=dict(type="object", properties={})),
    dict(name="open_url",
         description="Open a website in the user's own default browser — their Chrome (http/https only), e.g. YouTube, Facebook. It opens right where they already browse. For songs or videos use play_youtube instead — it starts playback itself.",
         parameters=dict(type="object", properties=dict(
             url=dict(type="string", description="https://… link"),
             ), required=["url"])),
    dict(name="open_windows_settings",
         description="Open Windows Settings at a section (bluetooth, wifi, display, sound, personalization, windows_update, network, apps, privacy).",
         parameters=dict(type="object", properties=dict(section=dict(type="string", enum=["bluetooth", "wifi", "display", "sound", "personalization", "windows_update", "network", "apps", "privacy"])), required=["section"])),
    dict(name="search_web",
         description="Live web search. Results come back with URLs; never invent answers when this fails.",
         parameters=dict(type="object", properties=dict(query=dict(type="string")), required=["query"])),
    dict(name="get_latest_news",
         description="Live news search with publication dates and links.",
         parameters=dict(type="object", properties=dict(topic=dict(type="string")), required=["topic"])),
    dict(name="list_wifi_networks",
         description="List the Wi-Fi networks Windows can see right now, with signal strength, plus the network currently connected (read-only).",
         parameters=dict(type="object", properties={})),
    # v13.11 — the R2 SCREEN verbs (user report: "it still cannot SEE the
    # screen"): they ride the audio path as REQUESTS only — each parks on the
    # Allow/Deny banner with the exact payload and runs solely after the human
    # presses Allow, then the real result comes back for the model to narrate.
    # explain_screenshot left this group in v13.14 (R1 override above): the
    # user explicitly rejected the card for "what is on the screen?" asks.
    dict(name="explain_screenshot",
         description=("Look at the user's current screen and describe what is ACTUALLY on it. "
                      "Use when the user asks what is on the screen, asks to read/see the screen "
                      "(e.g. 'screen ta dekho', 'screen e ki ache'), or you need to know what "
                      "they are looking at before acting. It runs immediately when the user asks "
                      "— read the returned description aloud in the "
                      "user's language. Never claim you can see the screen without this tool's "
                      "result — if it fails, say the honest error."),
         parameters=dict(type="object", properties={})),
    dict(name="screen_click",
         description=("Find an element on the user's screen by its visible text/shape and click its "
                      "center. Use when the user asks to click, tap, or press something ON THE "
                      "SCREEN (Bangla or English). target = the element exactly as the user named "
                      "it, in their words — never add 'screen' words to the target. It runs as "
                      "soon as the user asks it. Then "
                      "report what actually happened: which label/position was clicked, or that "
                      "the element was not found — never guess."),
         parameters=dict(type="object", properties=dict(
             target=dict(type="string", description="what to click, in the user's own words (1..200 chars)")),
             required=["target"])),
    dict(name="double_click",
         description=("Double-click an element on the user's screen by its visible text/shape "
                      "(found by vision, clicked twice rapidly at its center — a real OS "
                      "double-click for opening or renaming). Use when the user asks to "
                      "double-click something. Report the label/position clicked, or that "
                      "the element was not found — never guess."),
         parameters=dict(type="object", properties=dict(
             target=dict(type="string", description="what to double-click, in the user's own words (1..200 chars)")),
             required=["target"])),
    dict(name="screen_type",
         description=("Type text into the control the user points at on their screen; optionally "
                      "click target first, then type. Use only when the user explicitly asks to "
                      "type/enter text on the screen. text = exactly what to type, nothing "
                      "added; target = optional element to click before typing. It runs as soon "
                      "as the user asks. Report what actually happened — where the text "
                      "went or that the target was not found."),
         parameters=dict(type="object", properties=dict(
             text=dict(type="string", description="the text to type (1..500 chars)"),
             target=dict(type="string", description="optional: where to type (clicked first, found by vision)")),
             required=["text"])),
    dict(name="open_folder",
         description=("Open File Explorer AT a real folder: path = a known name (downloads, "
                      "documents, desktop, pictures, music, videos) or an existing directory. "
                      "The folder must already exist. Brings the Explorer window to the "
                      "front and reports honestly if Windows blocked the switch."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="known folder name or existing directory path")),
             required=["path"])),
    dict(name="analyze_screen",
         description=("Read the current screen's text (OCR) and its UI elements (Windows UI "
                      "Automation). STRICTLY ON-DEVICE: the screenshot never leaves this machine. "
                      "Use before acting on the screen, or when the user asks what is on it. "
                      "window = optional title substring; omit for the foreground window. "
                      "Reports which channels were actually checked."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="window title substring; omit for the foreground window")),
             required=[])),
    dict(name="find_ui_element",
         description=("Locate one named element (button, field, tab) in the window's UI "
                      "Automation tree — read-only. Returns found=false with an honest reason "
                      "when it is not there; never returns guessed coordinates. Use its result "
                      "as the name for click_ui_element."),
         parameters=dict(type="object", properties=dict(
             name=dict(type="string", description="exact accessible element name from analyze_screen"),
             window=dict(type="string", description="window title substring; omit for the foreground window")),
             required=["name"])),
    dict(name="click_ui_element",
         description=("REALLY click a named element on the user's screen: the UI Automation "
                      "tree's exact rectangle first, the vision locate ladder as fallback. Use "
                      "after find_ui_element when the user asked to press something. Runs "
                      "directly — the user asked for this click, so no approval card. Report "
                      "what actually happened — the method used and the real position, or the "
                      "honest failure — then verify with verify_action."),
         parameters=dict(type="object", properties=dict(
             name=dict(type="string", description="exact element name from find_ui_element (never coordinates)"),
             window=dict(type="string", description="window title substring; omit for the foreground window")),
             required=["name"])),
    dict(name="verify_action",
         description=("Re-read the screen AFTER an action and report honestly: expect_text = "
                      "text that must now be on screen (OCR), expect_element = element that must "
                      "now exist (UIA), expect_gone = thing that must no longer be visible. "
                      "checked=false means a needed backend was missing — never treat that as a "
                      "pass. Use the reason to decide the retry."),
         parameters=dict(type="object", properties=dict(
             expect_text=dict(type="string", description="text that must now be on screen (OCR)"),
             expect_element=dict(type="string", description="element that must now exist (UIA)"),
             expect_gone=dict(type="string", description="thing that must no longer be visible"),
             window=dict(type="string", description="window title substring; omit for the foreground window")),
             required=[])),
    # v13.15 — the user's "add all 14" round: everyday verbs now ride voice too
    # (write/read/remember/forget were chat-only; the rest are new this round).
    dict(name="write_file",
         description=("Write text to a file inside the user's folders (creates parent folders). Use when the user asks to save, note or write something down by voice. Report the path written and its size."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="file path to write"),
             content=dict(type="string", description="the text to write")), required=["path", "content"])),
    dict(name="read_file",
         description=("Read a text file inside the user's folders and report its contents. Use when the user asks what a file says."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="path of the file to read")), required=["path"])),
    dict(name="remember_memory",
         description=("Save a durable fact about the user so it can be recalled later. Use only when the user asks you to remember something. Keep text short and in the user's own words."),
         parameters=dict(type="object", properties=dict(
             text=dict(type="string", description="the fact to remember, short and exact"),
             kind=dict(type="string", description="fact, preference, goal or episode (default fact)")), required=["text"])),
    dict(name="forget_memory",
         description=("Forget a saved memory matching the query. Use when the user asks you to forget something they told you before. Report exactly what was forgotten."),
         parameters=dict(type="object", properties=dict(
             query=dict(type="string", description="what to look for in the saved memories")), required=["query"])),
    dict(name="search_files",
         description=("Find files or folders by (part of) their name inside the user's folders. Use when the user asks where something is. Report the matching paths."),
         parameters=dict(type="object", properties=dict(
             query=dict(type="string", description="name text to look for"),
             max_results=dict(type="integer", description="how many matches at most (default 20)")), required=["query"])),
    dict(name="get_clipboard",
         description=("Read what is currently on the clipboard (what the user just copied). Use when they ask what they copied (for example 'copy করা লেখাটা কী?'). Report the text exactly."),
         parameters=dict(type="object", properties={})),
    dict(name="set_clipboard",
         description=("Put text onto the clipboard so the user can paste it anywhere. Use when they say 'এই লেখাটা clipboard-এ রাখো'. Report how many characters were placed."),
         parameters=dict(type="object", properties=dict(
             text=dict(type="string", description="the text to copy")), required=["text"])),
    dict(name="calculate",
         description=("Do exact arithmetic: expression is math only (numbers, + - * / % ** and parentheses). Use when the user asks 'কত হয়?'. Report the result number."),
         parameters=dict(type="object", properties=dict(
             expression=dict(type="string", description="the arithmetic to evaluate")), required=["expression"])),
    dict(name="list_windows",
         description=("List the windows currently open on this PC (their titles). Use when the user asks which windows are open. Report the titles."),
         parameters=dict(type="object", properties={})),
    dict(name="lock_pc",
         description=("Lock the Windows PC immediately. Use when the user says 'PC lock করো'. Report that it is locked."),
         parameters=dict(type="object", properties={})),
    dict(name="play_media",
         description=("Play a local media file — or the first song/video inside a folder — with the default player. Use for local files, not YouTube. Report what was opened."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="media file path, or a folder of media")), required=["path"])),
    dict(name="search_browser",
         description=("Search the web: opens Google results for the query in the user's own Chrome. Use when the user asks to search for something. Report the search url opened."),
         parameters=dict(type="object", properties=dict(
             query=dict(type="string", description="what to search for")), required=["query"])),
    dict(name="set_reminder",
         description=("Set a reminder: text plus when — in_minutes from now, or at HH:MM clock time. Use when the user says 'মনে করিয়ে দিও'. It surfaces on their next interaction once due. Confirm the due time you set."),
         parameters=dict(type="object", properties=dict(
             text=dict(type="string", description="what to remind about"),
             in_minutes=dict(type="integer", description="minutes from now"),
             at=dict(type="string", description="local time HH:MM")), required=["text"])),
    dict(name="read_image_file",
         description=("Read an image file inside the user's folders: describe it and read ALL text visible in it (pages, bills, receipts). Use when the user says 'এই ছবিটা পড়ো'. Report the text found plus a short description."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="path of the image file"),
             question=dict(type="string", description="optional: what to look for in the image")), required=["path"])),
    # v13.16 — EVERY remaining ALLOW verb joins voice (user directive
    # 2026-12-25: "আমিই তো বলব" — the user's own spoken instruction is the
    # consent, on voice exactly as on chat). run_shell alone stays undeclared:
    # it is DENY in the contract on every path, voice included.
    dict(name="write_document",
         description=("Create a NEW Word .docx file with a title and paragraphs, through Word\'s native API. Use when the user asks to create/write a Word document. Refuses to overwrite an existing file. Report that it was created and verified."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="path of the new .docx file"),
             title=dict(type="string", description="optional document title (heading)"),
             paragraphs=dict(type="array", description="paragraph texts, one per item",
                               items=dict(type="string"))), required=["path", "paragraphs"])),
    dict(name="list_app_recipes",
         description=("List AURA's remembered app recipes: successful multi-step sequences per goal/app. Use when the user asks what AURA remembers about how it solved tasks before."),
         parameters=dict(type="object", properties=dict())),
    dict(name="forget_recipe",
         description=("Forget remembered app recipes by app name and/or goal text. Use when the user asks AURA to forget a remembered way of doing something."),
         parameters=dict(type="object", properties=dict(
             app=dict(type="string", description="app/window name to forget recipes for"),
             goal=dict(type="string", description="the remembered goal text to forget")))),
    dict(name="office_status",
         description=("Report whether Word and Excel are running and which documents/workbooks are open. Use before driving a live Office window, or when the user asks what is open in Word/Excel."),
         parameters=dict(type="object", properties=dict())),
    dict(name="office_insert_text",
         description=("Type text at the cursor of the OPEN Word document, through Word itself. Use when the user asks to write/add text in their open Word document. Fails honestly when Word or a document is not open."),
         parameters=dict(type="object", properties=dict(
             text=dict(type="string", description="the text to insert at the cursor")), required=["text"])),
    dict(name="office_set_cell",
         description=("Set a cell (by address like B3) in the OPEN Excel workbook, through Excel itself. Use when the user asks to put a value into their open spreadsheet. Fails honestly when Excel or a workbook is not open."),
         parameters=dict(type="object", properties=dict(
             address=dict(type="string", description="cell address like B3"),
             value=dict(type="string", description="value to set (string, number or boolean)"),
             sheet=dict(type="string", description="optional sheet name")), required=["address", "value"])),
    dict(name="edit_spreadsheet",
         description=("Set cells in an Excel .xlsx file by address (e.g. A1, B2), through Excel\'s native API — creates the file/sheet when missing. Use when the user asks to put values into a spreadsheet. If the file is open in Excel it will fail honestly; then close it there or use the GUI. Report the cells set and verified."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="path of the .xlsx file"),
             sheet=dict(type="string", description="optional sheet name"),
             cells=dict(type="object", description="map of cell address to value, e.g. {A1: Name, B2: 42}",
                        properties=dict())), required=["path", "cells"])),
    dict(name="read_document",
         description=("Read a PDF, Word or Excel file inside the user's folders and report its text. Use when they ask what a document says. Report the text (note when only the first part is shown)."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="path of the .pdf/.docx/.xlsx file")), required=["path"])),
    dict(name="read_page",
         description=("Fetch a web page by its http/https address and read its text. Use when the user gives a link to read. Report the page content, honestly if it could not be fetched."),
         parameters=dict(type="object", properties=dict(
             url=dict(type="string", description="the http/https page address")), required=["url"])),
    dict(name="search_contact",
         description=("Look up a contact by name (optionally on one platform). Use when the user asks for someone's details. Report exactly what was found — never invent a contact."),
         parameters=dict(type="object", properties=dict(
             name=dict(type="string", description="the person's name to look up"),
             platform=dict(type="string", description="whatsapp, messenger, telegram, sms or mail (optional)")), required=["name"])),
    dict(name="browser_key",
         description=("Send a browser navigation key to the open Chrome window: back, forward or reload. Use when the user says 'পেজটা refresh করো' or 'আগের পেজে যাও'. Report what was sent."),
         parameters=dict(type="object", properties=dict(
             action=dict(type="string", description="back, forward or reload")), required=["action"])),
    dict(name="cancel_shutdown",
         description=("Cancel a timed PC shutdown that was scheduled earlier. Use when the user says 'shutdown cancel করো'. Report whether Windows accepted the cancellation."),
         parameters=dict(type="object", properties={})),
    dict(name="shutdown_pc",
         description=("Schedule the PC to power off after the given minutes (minimum 1). Use only when the user explicitly asks for a timed shutdown. Report the delay set and that cancel_shutdown can call it off."),
         parameters=dict(type="object", properties=dict(
             in_minutes=dict(type="integer", description="minutes from now (1..1440)")), required=["in_minutes"])),
    dict(name="empty_recycle_bin",
         description=("Permanently empty the Windows Recycle Bin. Use only when the user explicitly asks. Report that it is emptied — files are gone for good, not staged."),
         parameters=dict(type="object", properties={})),
    dict(name="capture_screen",
         description=("Capture the current screen (image + UI element tree). Use before analyzing or finding elements. Report that the screen was captured."),
         parameters=dict(type="object", properties={})),
    dict(name="capture_window",
         description=("Capture one named window's image. Needs the session token returned by capture_screen. Use when the user asks to look at a specific window closely."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="window title substring"),
             session_token=dict(type="string", description="the token from the capture_screen result")), required=["window", "session_token"])),
    dict(name="record_screen",
         description=("Record a short screen video (2..10 seconds) and report the file. Use when the user asks to record what is happening on screen."),
         parameters=dict(type="object", properties=dict(
             seconds=dict(type="integer", description="how long to record, 2..10")), required=["seconds"])),
    dict(name="trash",
         description=("Move a file or folder inside the user's allowed folders to the Recycle Bin (recoverable). Use when the user asks to delete something. Report the path moved."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="the file or folder to move to the Recycle Bin")), required=["path"])),
    dict(name="rename_file",
         description=("Rename a file or folder inside the user's allowed folders (refuses to overwrite). Use when the user asks to rename something. Report from → to."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="the file or folder to rename"),
             new_name=dict(type="string", description="the new name only, no path")), required=["path", "new_name"])),
    dict(name="copy_file",
         description=("Copy a file to a destination path or into a folder (refuses to overwrite). Use when the user asks to copy something. Report from → to and size."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="the source file"),
             dest=dict(type="string", description="destination path, or an existing folder")), required=["path", "dest"])),
    dict(name="move_file",
         description=("Move a file or folder to a destination path or into a folder (refuses to overwrite). Use when the user asks to move something. Report from → to."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="the source file or folder"),
             dest=dict(type="string", description="destination path, or an existing folder")), required=["path", "dest"])),
    dict(name="zip_folder",
         description=("Zip a folder (default archive beside it). Use when the user asks to zip or compress a folder. Report the archive path and file count."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="the folder to archive"),
             dest=dict(type="string", description="the .zip path (optional)")), required=["path"])),
    dict(name="unzip_archive",
         description=("Extract a .zip file into a folder beside it (or dest). Use when the user asks to unzip/extract. Report where it went and how many files."),
         parameters=dict(type="object", properties=dict(
             path=dict(type="string", description="the .zip file"),
             dest=dict(type="string", description="folder to extract into (optional)")), required=["path"])),
    dict(name="draft_message",
         description=("Draft a message on a channel (mail/whatsapp/telegram/sms/messenger) to a target, without sending. Use when the user asks to write a message. Report the draft id."),
         parameters=dict(type="object", properties=dict(
             channel=dict(type="string", description="mail, whatsapp, telegram, sms or messenger"),
             target=dict(type="string", description="who it is for"),
             body=dict(type="string", description="the message text")), required=["channel", "target", "body"])),
    dict(name="send_message",
         description=("Send a previously saved draft by its draft_id. Use when the user confirms 'ওই draft-টা পাঠিয়ে দাও'. Report exactly what was sent."),
         parameters=dict(type="object", properties=dict(
             draft_id=dict(type="string", description="the saved draft to send")), required=["draft_id"])),
    dict(name="fill_form",
         description=("Fill a web form's fields by selector without submitting. Use when the user asks to fill a form. Report what was filled."),
         parameters=dict(type="object", properties=dict(
             selector=dict(type="string", description="the form's selector"),
             values=dict(type="object", description="field name → value text",
                         properties=dict())), required=["selector", "values"])),
    dict(name="submit_form",
         description=("Submit a previously filled form by its form_id. Use when the user asks to submit. Report the submission result honestly."),
         parameters=dict(type="object", properties=dict(
             form_id=dict(type="string", description="the filled form to submit")), required=["form_id"])),
    dict(name="focus_window",
         description=("Bring a window to the front. Omit window to focus the one currently in front. Use when the user asks to focus or switch to a window. Report whether it actually came to the front."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="window title substring (optional — omit for the foreground window)")), required=[])),
    dict(name="move_window",
         description=("Move/resize a named window to exact pixel x, y, width, height. Use when the user asks to place a window somewhere. Report the new geometry."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="window title substring"),
             x=dict(type="integer", description="left edge, screen pixels"),
             y=dict(type="integer", description="top edge, screen pixels"),
             width=dict(type="integer", description="width in pixels"),
             height=dict(type="integer", description="height in pixels")), required=["window", "x", "y", "width", "height"])),
    dict(name="click_at",
         description=("Click exact pixel coordinates inside a named window (offset from its top-left corner). Use only for coordinates the user or a previous analysis gave. Report the point clicked."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="window title substring"),
             x=dict(type="integer", description="pixels from the window's left edge"),
             y=dict(type="integer", description="pixels from the window's top edge")), required=["window", "x", "y"])),
    dict(name="click_element",
         description=("Click a named UI element (button, link, tab…) inside a named window by its accessible name — never coordinates. Report what was clicked."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="window title substring"),
             name=dict(type="string", description="the element's accessible name"),
             control_type=dict(type="string", description="button, edit, checkbox, link, tab… (optional)")), required=["window", "name"])),
    dict(name="set_window_state",
         description=("Minimize, maximize or restore a window. Omit window (or say 'this window') to act on the window currently in front. Use when the user asks to minimize/maximize/restore. Report the resulting state."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="window title substring (optional — omit for the foreground window)"),
             state=dict(type="string", description="minimized, maximized or restored")), required=["state"])),
    dict(name="close_window",
         description=("Close a window. Omit window to close the one currently in front. Use when the user asks to close an app window. Report honestly whether it closed."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="window title substring (optional — omit for the foreground window)")), required=[])),
    dict(name="set_value",
         description=("Set the text/value of a named field inside a named window. Use when the user asks to type something into a specific field. Report what was set."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="window title substring"),
             name=dict(type="string", description="the field's accessible name"),
             text=dict(type="string", description="the text to set")), required=["window", "name", "text"])),
    dict(name="type_keys",
         description=("Send keystrokes (including {ENTER}, {TAB} style keys) to a named window. Use when the user asks to type into the open app. Report the keys sent."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="window title substring"),
             keys=dict(type="string", description="the keys/text to send")), required=["window", "keys"])),
    dict(name="switch_browser_tab",
         description=("Switch to the next or previous tab in the browser window. Use when the user says 'পরের ট্যাবে যাও'. Report the direction switched."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="browser window title substring"),
             direction=dict(type="string", description="next or previous (optional)")), required=["window"])),
    dict(name="close_browser_tab",
         description=("Close a browser tab by its title text. Use when the user asks to close a tab. Report honestly whether it closed."),
         parameters=dict(type="object", properties=dict(
             tab=dict(type="string", description="the tab's title text")), required=["tab"])),
    dict(name="new_browser_tab",
         description=("Open a new tab in the user's Chrome window (Ctrl+T). Use when the user asks for a new tab. Report honestly whether a tab opened (tab counts before/after when countable)."),
         parameters=dict(type="object", properties=dict(
             window=dict(type="string", description="the browser window to open the tab in (default Chrome)")))),
    dict(name="connect_wifi",
         description=("Connect to a saved Wi-Fi network by its name (ssid). Use when the user asks to join a known network. Report the result honestly."),
         parameters=dict(type="object", properties=dict(
             ssid=dict(type="string", description="the saved network name")), required=["ssid"])),
    dict(name="set_wifi_state",
         description=("Turn Wi-Fi on or off. Use when the user asks to switch Wi-Fi. Report the new state."),
         parameters=dict(type="object", properties=dict(
             enabled=dict(type="boolean", description="true = on, false = off")), required=["enabled"])),
    dict(name="set_bluetooth_state",
         description=("Turn Bluetooth on or off. Use when the user asks to switch Bluetooth. Report the new state."),
         parameters=dict(type="object", properties=dict(
             enabled=dict(type="boolean", description="true = on, false = off")), required=["enabled"])),
    # v13.26.31 — CDP Phase B + MCP resources ride the voice path too (both
    # ALLOW: the spoken instruction is the consent, same rule as open_app).
    dict(name="open_cdp_chrome",
         description=("Open the user's own Chrome with loopback debugging on a separate AURA profile, so pages can be read as rendered and forms filled/submitted directly. Use when the user asks AURA to drive the browser itself — NOT for merely opening a link (open_url does that in their normal Chrome). Optional url opens after launch."),
         parameters=dict(type="object", properties=dict(
             url=dict(type="string", description="optional http/https page to open after launch")))),
    dict(name="mcp_resource",
         description=("List or read resources of a connected MCP server (server = its name or id from MCP Manager). Without uri it lists resources[{uri,name}]; with uri it reads that resource. If the server is not connected, say so honestly and point to MCP Manager."),
         parameters=dict(type="object", properties=dict(
             server=dict(type="string", description="MCP server name or id"),
             uri=dict(type="string", description="resource uri to read; omit to list")), required=["server"])),
]


# History: v13.11 let the three R2 screen verbs ride voice; v13.14.2 removed
# the approval card system-wide; v13.15 added write_file / forget_memory /
# read_image_file. click_ui_element has been R1 (direct voice) since v13.12.
# v13.16 (user directive 2026-12-25): EVERY contract-ALLOW verb may ride the
# audio path — the user speaks the instruction themselves ("আমিই তো বলব"), so
# voice is held to exactly the chat rule: the instruction is the consent.
# VOICE_RISK_OK names the verbs above R1 that this covers (R2/R3/R4);
# run_shell (R5, DENY) is the one verb never declared, on any path.
VOICE_RISK_OK = frozenset({
    # the original screen verbs (v13.11) + v13.15's three
    "screen_click", "double_click", "screen_type", "explain_screenshot",
    "write_file", "forget_memory", "read_image_file",
    # v13.16 — the rest of the risk verbs, by the user's explicit directive
    "copy_file", "empty_recycle_bin", "move_file", "rename_file",
    "unzip_archive", "zip_folder", "trash", "close_browser_tab", "new_browser_tab",
    "fill_form", "send_message", "submit_form", "shutdown_pc",
    "record_screen", "click_at", "click_element", "close_window", "set_window_state",
    "write_document", "edit_spreadsheet", "office_insert_text", "office_set_cell",
    "set_value", "type_keys", "connect_wifi",
    "set_bluetooth_state", "set_wifi_state",
})


def _validate_voice_params(params, where):
    """Google's Live validator is strict about declaration schemas — an
    array without `items` (or a property without `type`) gets the WHOLE
    session closed with code 1007 (field, 2026-12-25: write_document
    paragraphs lacked items; voice could not start at all). Fail HERE, at
    generation time, instead of on the user's microphone."""
    allowed = {"string", "number", "integer", "boolean", "array", "object"}

    def walk(schema, path):
        if not isinstance(schema, dict):
            raise ValueError(f"{path}: schema is not an object")
        t = schema.get("type")
        if t is None:
            raise ValueError(f"{path}: missing 'type'")
        if not isinstance(t, str) or t not in allowed:
            raise ValueError(f"{path}: unsupported type {t!r} (want one of {sorted(allowed)})")
        if t == "array":
            if "items" not in schema:
                raise ValueError(f"{path}: array without 'items' — Google closes the session")
            walk(schema["items"], f"{path}.items")
        elif t == "object":
            props = schema.get("properties")
            if not isinstance(props, dict):
                raise ValueError(f"{path}: object without 'properties'")
            for k, v in props.items():
                walk(v, f"{path}.{k}")

    if not isinstance(params, dict) or params.get("type") != "object":
        raise ValueError(f"{where}: parameters must be type 'object'")
    walk(params, where)
    props = params.get("properties") or {}
    for r in params.get("required") or []:
        if r not in props:
            raise ValueError(f"{where}: required {r!r} is not a declared property")


def voice_tools(m):
    """Validate the voice allow-list against the contract, then emit it.

    A voice tool must exist in the contract and be R0/R1 — or one of the
    risk verbs in VOICE_RISK_OK (v13.16: every ALLOW verb; the user's spoken
    instruction is the consent). R5/DENY (run_shell) is never declared.
    Anything else fails loudly.
    """
    by = {t['verb']: t for t in list(m['tools']) + list(EXTRA_VERBS)}
    for tool in VOICE_TOOLS:
        spec = by.get(tool['name'])
        if spec is None:
            sys.exit(f"voice tool {tool['name']!r} is not in the contract")
        if spec['cls'] not in ('R0', 'R1') and tool['name'] not in VOICE_RISK_OK:
            sys.exit(f"voice tool {tool['name']!r} is {spec['cls']} — only R0/R1 "
                     f"and the VOICE_RISK_OK verbs may ride the audio path")
    for tool in VOICE_TOOLS:
        try:
            _validate_voice_params(tool.get("parameters") or {}, f"voice tool {tool['name']!r}")
        except ValueError as exc:
            sys.exit(f"invalid voice declaration: {exc}")
    return VOICE_TOOLS


def args_schema(verb):
    spec = ARGS.get(verb)
    if spec is None:
        return {'type': 'object', 'additionalProperties': False, 'maxProperties': 0,
                'description': 'takes no typed arguments'}
    return {'type': 'object', 'additionalProperties': False,
            'required': spec['required'], 'properties': spec['properties']}

def load():
    m = json.loads(MODEL.read_text(encoding='utf-8'))
    if m.get('version') != '7.0':
        sys.exit(f'model version is {m.get("version")}, expected 7.0 — re-export from the HTML')
    return m

# Risk-class overrides for verbs the v7 export pinned too strictly. The export
# itself is the user's reference input and is never edited; overrides live here.
# explain_screenshot: R2 -> R1 by the user's explicit directive (2026-12-25,
# v13.25.3 (user directive — "smart" scope): a SMALL set of high-impact
# verbs parks for an explicit human Allow/Deny again. The machinery never
# left (ApprovalMinter HMAC tokens, AWAITING_APPROVAL, ConfirmResult, the
# banner) — v13.14.2 had only flipped every verdict to ALLOW. R3/R4 always
# CONFIRM; the two R2 verbs whose consequences can't be taken back by simply
# redoing the step (empty_recycle_bin, shutdown_pc) CONFIRM too. Everything
# else — including all other R2 writes/moves/clicks — stays instant: the
# user's instruction is still the consent for normal work. R5 stays DENY.
CONFIRM_VERBS = frozenset({
    "trash", "send_message", "submit_form",          # R3 / R4
    "empty_recycle_bin", "shutdown_pc",              # high-impact R2
    # v13.25.10: file operations that can destroy/move existing user data.
    # (write_file / edit_spreadsheet stay contract-ALLOW but confirm
    # CONDITIONALLY in policy.decide when overwriting an unknown file.)
    "move_file", "rename_file", "copy_file", "zip_folder",
})


def _verdict_approval(cls, verb=""):
    """Risk-class verdict + approval requirement (v13.25.3, see above).

    The scope guards in policy.py (file allow-list, untrusted-content rule,
    payload budget) run on every path regardless of verdict.
    """
    if cls == "R5":
        return "DENY", False
    if cls in ("R3", "R4") or verb in CONFIRM_VERBS:
        return "CONFIRM", True
    return "ALLOW", False


def all_tools(m):
    """The v7 model's verbs plus every appended (v13.0+) verb, one list."""
    return list(m['tools']) + list(EXTRA_VERBS)


def tools_schema(m):
    verbs = {}
    for t in all_tools(m):
        p = POLICY[t['cls']]
        verdict, needs_approval = _verdict_approval(t['cls'], t['verb'])
        verbs[t['verb']] = {
            'verb': t['verb'],
            'riskClass': t['cls'],
            'verdict': verdict,
            'requiresApproval': needs_approval,
            'timeoutMs': p['timeout_s'] * 1000,
            'idempotent': p['idempotent'],
            'scope': p['scope'],
            'returns': prose(t['verb'], 'returns', t['returns']),
            'argsSpec': prose(t['verb'], 'args', t['args']),   # model prose, normalised to English
            'argsSchema': args_schema(t['verb']),
        }
    return {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        '$id': 'https://aura.local/contracts/tools.schema.json',
        'title': 'AURA tool call envelope v7',
        'description': 'The entire action surface. Any verb not in this enum does not exist at runtime.',
        'type': 'object',
        'additionalProperties': False,
        'required': ['request_id', 'verb', 'args', 'approval_token'],
        'properties': {
            'request_id': {'type': 'string', 'pattern': '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'},
            'task_id': {'type': 'string', 'minLength': 1},
            'verb': {'enum': sorted(verbs)},
            'args': {'type': 'object'},
            'approval_token': {'type': ['string', 'null'], 'description': 'runtime-filled at execution for CONFIRM verbs after the human approves (v13.25.3); null otherwise'},
            'deadline_ms': {'type': 'integer', 'minimum': 0},
        },
        'x-verbs': verbs,
    }

def permission_matrix(m):
    rows = ['| verb | class | verdict | approval | timeout | idempotent | scope |',
            '|---|---|---|---|---|---|---|']
    for t in sorted(all_tools(m), key=lambda x: (x['cls'], x['verb'])):
        p = POLICY[t['cls']]
        verdict, needs_approval = _verdict_approval(t['cls'], t['verb'])
        rows.append(f"| `{t['verb']}` | {t['cls']} | {verdict} | {'yes' if needs_approval else 'no'} | "
                    f"{p['timeout_s']}s | {'yes' if p['idempotent'] else 'no'} | {p['scope']} |")
    head = ['# AURA — permission matrix (generated)', '',
            'Generated from `AURA_v7_model.json` by `agent/gen_contracts.py`. Do not edit by hand.', '',
            f'- verbs: **{len(all_tools(m))}**',
            f'- approval-required: **{sum(1 for t in all_tools(m) if _verdict_approval(t["cls"], t["verb"])[1])}**',
            f'- denied: **{sum(1 for t in all_tools(m) if _verdict_approval(t["cls"], t["verb"])[0] == "DENY")}**', '']
    return '\n'.join(head + rows) + '\n'

# ── IPC ops: the contract's prose lines, split into callable operations ─────
# The model lists channels with a message pair in each (e.g. "UserCommand / ConfirmResult").
# A pipe needs single verbs, so each pair becomes two ops with a typed payload.
IPC_OPS = {
    "UserCommand": {
        "direction": "ui→host→runtime", "kind": "request",
        "required": ["text", "lang"], "properties": {
            "text": {"type": "string", "minLength": 1, "maxLength": 8000},
            "lang": {"type": "string", "enum": ["bn", "en"]},
            "session_id": {"type": "string", "maxLength": 80},
            "untrusted_source": {"type": "boolean", "default": False},
            "persona_id": {"type": "string", "enum": ["friendly_clear", "concise", "detailed"]},
            "use_memory_context": {"type": "boolean", "default": False},
            "memory_ids": {"type": "array", "maxItems": 3, "uniqueItems": True,
                           "items": {"type": "string", "minLength": 1, "maxLength": 80}},
            "use_screen_context": {"type": "boolean", "default": False,
                                   "description": "consent: capture the named window, OCR it, "
                                                  "and pass the text to the plan as untrusted context"},
            "screen_window": {"type": "string", "minLength": 1, "maxLength": 120,
                              "description": "window title substring; required with use_screen_context"}},
    },
    "ConfirmResult": {
        "direction": "ui→runtime", "kind": "decision",
        "required": ["approval_id", "decision"], "properties": {
            "approval_id": {"type": "string", "minLength": 1, "maxLength": 80},
            "decision": {"type": "string", "enum": ["approve", "reject", "expired"]},
            "note": {"type": "string", "maxLength": 500}},
    },
    "IntakeFrame": {
        "direction": "host→runtime", "kind": "envelope",
        "required": ["source", "bytes_b64"], "properties": {
            "source": {"type": "string", "enum": ["voice", "screen", "os_event", "text"]},
            "bytes_b64": {"type": "string", "maxLength": 8_000_000},
            "meta": {"type": "object", "maxProperties": 20}},
    },
    "PlanStep": {
        "direction": "runtime internal", "kind": "request",
        "required": ["task_id", "verb", "args"], "properties": {
            "task_id": {"type": "string", "minLength": 1, "maxLength": 80},
            "verb": {"type": "string", "maxLength": 40},
            "args": {"type": "object"}},
    },
    "ActionResult": {
        "direction": "runtime→host", "kind": "response",
        "required": ["task_id", "verb", "ok", "evidence"], "properties": {
            "task_id": {"type": "string", "minLength": 1, "maxLength": 80},
            "verb": {"type": "string", "maxLength": 40},
            "ok": {"type": "boolean"},
            "evidence": {"type": "object", "description": "path+sha256, message_id, element snapshot — never the word 'success'"},
            "error": {"type": ["object", "null"]}},
    },
    "HealthProbe": {
        "direction": "ui→runtime", "kind": "probe",
        "required": [], "properties": {"deep": {"type": "boolean", "default": False}},
    },
    "CancelTask": {
        "direction": "ui→runtime", "kind": "control",
        "required": ["task_id"], "properties": {
            "task_id": {"type": "string", "minLength": 1, "maxLength": 80}},
    },
    # v13.26.44 — real pause/resume at step boundaries (EXECUTING ⇄ PAUSED
    # in task.py's machine); pause takes effect after the in-flight step.
    "PauseTask": {
        "direction": "ui→runtime", "kind": "control",
        "required": ["task_id"], "properties": {
            "task_id": {"type": "string", "minLength": 1, "maxLength": 80}},
    },
    "ResumeTask": {
        "direction": "ui→runtime", "kind": "control",
        "required": ["task_id"], "properties": {
            "task_id": {"type": "string", "minLength": 1, "maxLength": 80}},
    },
    "TaskList": {
        "direction": "ui→runtime", "kind": "query",
        "description": "v13.0 — the runtime's own task records: recent tasks, or one "
                       "task with its executed actions and trace events. Read-only.",
        "required": [], "properties": {
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            "task_id": {"type": "string", "minLength": 1, "maxLength": 80,
                        "description": "when set, the detail view of that one task"}},
    },
    "ToolInvoke": {
        "direction": "voice-relay→runtime", "kind": "request",
        "description": "structured tool call from the live voice session — the runtime's "
                       "gate judges every call; every ALLOW verb runs on the user's spoken "
                       "instruction (v13.16: the instruction is the consent, no approval "
                       "step exists); only the R5 DENY verb (run_shell) is refused",
        "required": ["verb", "args"],
        "properties": {
            "verb": {"type": "string", "maxLength": 40},
            "args": {"type": "object", "maxProperties": 20},
            "session_id": {"type": "string", "maxLength": 80}}},
    "SoulGet": {
        "direction": "ui→host→runtime", "kind": "request",
        "required": [], "properties": {},
        "description": "v13.21 — the user's Soul (name/identity/style/principles) + defaults + rendered prompt"},
    "SoulPut": {
        "direction": "ui→host→runtime", "kind": "request",
        "required": [], "properties": {
            "name": {"type": "string", "maxLength": 40},
            "identity": {"type": "string", "maxLength": 600},
            "style": {"type": "string", "maxLength": 600},
            "principles": {"type": "array", "maxItems": 12,
                           "items": {"type": "string", "maxLength": 200}}},
        "description": "v13.21 — merge + validate + persist the Soul (tone/identity only)"},
    "MemoryManage": {
        "direction": "ui→runtime", "kind": "user-owned memory management",
        "required": ["action"], "properties": {
            "action": {"type": "string", "enum": ["list", "search", "remember", "edit", "forget",
                                                  "stats", "reindex", "prefs", "extract",
                                                  "emotion_prefs", "emotion_state", "emotion_voice"]},
            "query": {"type": "string", "maxLength": 200},
            "text": {"type": "string", "minLength": 1, "maxLength": 2000},
            "kind": {"type": "string", "enum": ["fact", "preference", "project", "other"]},
            "memory_id": {"type": "string", "minLength": 1, "maxLength": 80},
            "consent": {"type": "boolean"},
            # v13.23 — the Memory page lists/searches with an explicit bound
            "limit": {"type": "integer", "minimum": 1, "maximum": 300},
            # v13.24 — automatic-memory prefs (Settings → Memory mirrors here)
            "automatic": {"type": "boolean"},
            "categories": {"type": "array", "items": {"type": "string"}},
            "retention_days": {"type": "integer", "minimum": 0, "maximum": 3650},
            # v13.25 — voice-emotion features from the shell's level frames
            "energy": {"type": "number"}, "variation": {"type": "number"},
            "rate": {"type": "number"}},
    },
    "ScreenPreview": {
        "direction": "ui→runtime", "kind": "request",
        "description": "v13.12 — the MEDIA LINK panel's capture (STONIC's /v1/computer/screenshot): "
                       "one screenshot for the UI preview, base64-encoded back, the file deleted "
                       "before returning. No path in, nothing kept on disk.",
        "required": [], "properties": {},
    },
    "UpdateOffer": {
        "direction": "updater→ui", "kind": "offer",
        "required": ["version", "sha256", "signature"], "properties": {
            "version": {"type": "string", "maxLength": 40},
            "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "signature": {"type": "string", "minLength": 32, "maxLength": 512},
            "notes_url": {"type": "string", "maxLength": 2048}},
    },
    # ── Skill Engine ops (v13.26) — were hand-added to ipc.schema.json;
    # now true source so regeneration keeps them.
    'SkillConfigure': {'description': "v13.26 — merge a skill's configuration JSON (validated against its declared keys; "
                'no secrets stored)',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'config': {'type': 'object'}, 'id': {'maxLength': 128, 'type': 'string'}},
 'required': ['id', 'config']},
    'SkillDelete': {'description': 'v13.26 — remove a skill registration (user/imported/learned only; built-ins '
                'cannot be deleted)',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'id': {'maxLength': 128, 'type': 'string'}},
 'required': ['id']},
    'SkillDisable': {'description': 'v13.26 — disable a skill (matcher then ignores it completely)',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'id': {'maxLength': 128, 'type': 'string'}},
 'required': ['id']},
    'SkillDraftApprove': {'description': 'v13.26 — approve a learned draft: creates the skill enabled, trust=user_approved',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'id': {'maxLength': 128, 'type': 'string'}},
 'required': ['id']},
    'SkillDraftReject': {'description': 'v13.26 — reject a learned draft (kept for audit, never offered again)',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'id': {'maxLength': 128, 'type': 'string'}},
 'required': ['id']},
    'SkillDrafts': {'description': "v13.26 — pending learned-skill drafts awaiting the user's approval",
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {},
 'required': []},
    'SkillEnable': {'description': 'v13.26 — enable an installed skill',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'id': {'maxLength': 128, 'type': 'string'}},
 'required': ['id']},
    'SkillExecutableSet': {'description': 'v13.26.1 — turn executable-skill execution on/off engine-wide (default OFF; '
                'trusted+enabled per skill still required)',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'enabled': {'type': 'boolean'}},
 'required': ['enabled']},
    'SkillExecutableTrust': {'description': 'v13.26.1 — trust the EXACT current executable package digest (any later file '
                'change voids the trust); records an approval row',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'id': {'maxLength': 128, 'type': 'string'}},
 'required': ['id']},
    'SkillExecute': {'description': 'v13.26.1 — run a goal with a specific enabled skill: knowledge/learned via the '
                'normal planner path; executable via the restricted runner when trusted + engine '
                'on',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'goal': {'maxLength': 2000, 'type': 'string'},
                'id': {'maxLength': 128, 'type': 'string'},
                'tool': {'maxLength': 128, 'type': 'string'}},
 'required': ['id', 'goal']},
    'SkillGet': {'description': 'v13.26 — one skill record + manifest detail + recent history',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'id': {'maxLength': 128, 'type': 'string'}},
 'required': ['id']},
    'SkillHistory': {'description': "v13.26 — a skill's execution history, newest first",
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'id': {'maxLength': 128, 'type': 'string'}, 'limit': {'type': 'integer'}},
 'required': ['id']},
    'SkillImport': {'description': 'v13.26 — validate (dry_run) or install a skill package from a local folder/ZIP '
                'path; never auto-enables',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'dry_run': {'type': 'boolean'}, 'path': {'maxLength': 1024, 'type': 'string'}},
 'required': ['path']},
    'SkillList': {'description': 'v13.26 — Skill Engine: list registered skills + counts '
                '(Library/Installed/Learned/pending)',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {},
 'required': []},
    'SkillMarketplace': {'description': 'v13.26.1 — fetch + validate a marketplace index JSON (https only, size-capped); '
                'nothing installs yet',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'url': {'maxLength': 1024, 'type': 'string'}},
 'required': ['url']},
    'SkillMarketplaceInstall': {'description': 'v13.26.1 — download a marketplace package (https, digest-verified, '
                'package-security scanned) and install it DISABLED',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'sha256': {'maxLength': 64, 'type': 'string'},
                'url': {'maxLength': 1024, 'type': 'string'}},
 'required': ['url', 'sha256']},
    'SkillSyncExport': {'description': 'v13.26.1 — export the skill library (packages + records, no secrets) into a '
                'folder; point it at a Drive/Dropbox-synced folder for cloud carry-over',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'path': {'maxLength': 1024, 'type': 'string'}},
 'required': ['path']},
    'SkillSyncImport': {'description': 'v13.26.1 — import a previously exported library folder; skills arrive DISABLED, '
                'existing identical skills are skipped',
 'direction': 'ui→host→runtime',
 'kind': 'request',
 'properties': {'path': {'maxLength': 1024, 'type': 'string'}},
 'required': ['path']},
    'McpAddServer': {'description': 'MCP Phase 1 — add a server from a validated config object; connect=true probes '
                'and discovers immediately.',
 'direction': 'ui→runtime',
 'kind': 'request',
 'properties': {'config': {'type': 'object'}, 'connect': {'default': False, 'type': 'boolean'}},
 'required': ['config']},
    'McpConfigure': {'description': 'MCP Phase 1 — toggle read_only / enabled / auto_connect on one server.',
 'direction': 'ui→runtime',
 'kind': 'request',
 'properties': {'auto_connect': {'type': 'boolean'},
                'enabled': {'type': 'boolean'},
                'read_only': {'type': 'boolean'},
                'server_id': {'maxLength': 80, 'minLength': 1, 'type': 'string'}},
 'required': ['server_id']},
    'McpReadResource': {'description': 'MCP Phase 1.1 — read one resource from a connected server (resources/read), bounded; used by the MCP Manager page Read button. The agent reaches the same through the mcp_resource verb.',
 'direction': 'ui→runtime',
 'kind': 'request',
 'properties': {'server_id': {'maxLength': 80, 'minLength': 1, 'type': 'string'},
                'uri': {'maxLength': 2048, 'minLength': 1, 'type': 'string'}},
 'required': ['server_id', 'uri']},
    'McpRemoveServer': {'description': 'MCP Phase 1 — remove a configured server (disconnects it first; its tools '
                'unregister).',
 'direction': 'ui→runtime',
 'kind': 'request',
 'properties': {'server_id': {'maxLength': 80, 'minLength': 1, 'type': 'string'}},
 'required': ['server_id']},
    'McpServerAction': {'description': 'MCP Phase 1 — connect | disconnect | enable | disable one server.',
 'direction': 'ui→runtime',
 'kind': 'request',
 'properties': {'action': {'enum': ['connect', 'disconnect', 'enable', 'disable'],
                           'type': 'string'},
                'server_id': {'maxLength': 80, 'minLength': 1, 'type': 'string'}},
 'required': ['server_id', 'action']},
    'McpServers': {'description': 'MCP Phase 1 — configured servers with live status, discovered tools and recent '
                'audit activity. Read-only.',
 'direction': 'ui→runtime',
 'kind': 'query',
 'properties': {},
 'required': []},
    # ── MCP Manager ops (Phase 1).
    # ── Speaker verification ops (AUTH-01/02, v13.26.42): enrollment and
    # per-utterance verification run ON-DEVICE (ONNX CAM++); audio here is
    # 16 kHz PCM16 base64 and never leaves the PC for speaker checks.
    "VoiceEnroll": {
        "direction": "ui→runtime", "kind": "request",
        "description": "enroll the owner's voiceprint from utterance samples (PCM16 16kHz base64); builds the encrypted centroid",
        "required": ["samples"], "properties": {
            "samples": {"type": "array", "minItems": 1, "maxItems": 8,
                        "items": {"type": "string", "maxLength": 2000000}}}},
    "VoiceVerify": {
        "direction": "ui→runtime", "kind": "request",
        "description": "verify one utterance against the enrolled voiceprint -> owner|grey|unknown|unavailable|not_enrolled (+cosine score)",
        "required": ["audio"], "properties": {
            "audio": {"type": "string", "minLength": 1, "maxLength": 4000000}}},
    "VoiceProfile": {
        "direction": "ui→runtime", "kind": "query",
        "description": "voiceprint status / hard-delete / kick off the one-time speaker-model download",
        "required": [], "properties": {
            "action": {"type": "string", "enum": ["status", "delete", "download_model"], "default": "status"}}},
}

def ipc_schema(m):
    return {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        '$id': 'https://aura.local/contracts/ipc.schema.json',
        'title': 'AURA IPC envelope v7',
        'description': 'Every bridge call. Unknown fields are rejected, not ignored.',
        'type': 'object',
        'additionalProperties': False,
        'required': ['v', 'id', 'op', 'payload', 'token'],
        'properties': {
            'v': {'const': 7},
            'id': {'type': 'string', 'description': 'correlation id, echoed in every log line'},
            'op': {'enum': sorted(IPC_OPS)},
            'payload': {'type': 'object'},
            'token': {'type': 'string', 'description': 'per-session token minted at sidecar spawn'},
            'deadline_ms': {'type': 'integer', 'minimum': 0},
        },
        'x-ops': IPC_OPS,
        'x-channels': [{'from': c['from'], 'to': c['to'], 'channel': c['channel'],
                        'auth': c['auth'], 'timeout': c.get('timeout', '—'), 'messages': c['msg']}
                       for c in m['ipc']],
    }

# ── the real capability registry for the desktop Skills page (v13.0) ────────
# Same source of truth as the policy engine: what the contract says, in English,
# grouped for humans. The UI never invents a capability this file does not list.
def _category(verb: str, cls: str) -> str:
    v = verb
    if v in ("screen_click", "double_click", "screen_type", "explain_screenshot", "take_screenshot",
             "record_screen", "capture_window",
             "capture_screen", "analyze_screen", "find_ui_element", "click_ui_element",
             "verify_action"):
        return "Screen & vision"
    if v in ("get_volume", "set_volume", "adjust_volume", "set_mute", "set_brightness",
             "media_control"):
        return "Sound & display"
    if v in ("open_url", "read_page", "list_browser_tabs", "close_browser_tab", "new_browser_tab",
             "switch_browser_tab", "play_youtube", "open_cdp_chrome"):
        return "Browser & media"
    # v13.26.31: MCP-surfaced capability (static verbs that serve MCP servers;
    # the dynamic mcp__<server>__<tool> verbs it discovers get this too).
    if v == "mcp_resource" or v.startswith("mcp__"):
        return "MCP"
    if v in ("open_app", "open_windows_settings", "focus_window", "move_window",
             "close_window", "set_window_state", "click_at", "click_element", "set_value", "type_keys",
             "scroll"):
        return "Windows control"
    if v in ("get_system_status", "system_doctor"):
        return "System"
    if v in ("list_wifi_networks", "connect_wifi", "set_wifi_state", "set_bluetooth_state"):
        return "Network"
    if v in ("get_weather", "search_web", "get_latest_news"):
        return "Internet & research"
    if v in ("remember_memory", "forget_memory", "recall_memory",
             "list_app_recipes", "forget_recipe"):
        return "Memory"
    if v in ("draft_message", "send_message", "search_contact", "fill_form", "submit_form"):
        return "Messaging & forms"
    if v in ("read_file", "write_file", "trash", "run_shell", "open_folder",
             "search_files", "rename_file", "copy_file", "move_file",
             "zip_folder", "unzip_archive", "read_document", "empty_recycle_bin",
             "write_document", "edit_spreadsheet",
             "office_status", "office_insert_text", "office_set_cell"):
        return "Files & shell"
    if v in ("get_clipboard", "set_clipboard", "lock_pc", "calculate", "set_reminder",
             "shutdown_pc", "cancel_shutdown"):
        return "System"
    if v in ("search_browser", "browser_key", "play_media"):
        return "Browser & media"
    if v == "list_windows":
        return "Windows control"
    if v == "read_image_file":
        return "Screen & vision"
    return "Other"


def tool_registry(m):
    rows = []
    for t in sorted(all_tools(m), key=lambda x: (x['cls'], x['verb'])):
        p = POLICY[t['cls']]
        verdict, needs_approval = _verdict_approval(t['cls'], t['verb'])
        rows.append({
            'verb': t['verb'],
            'risk_class': t['cls'],
            'requires_approval': needs_approval,
            'verdict': verdict,
            'scope': p['scope'],
            'category': _category(t['verb'], t['cls']),
            'description': prose(t['verb'], 'returns', t['returns']),
            'args': prose(t['verb'], 'args', t['args']),
        })
    return rows


def main():
    m = load()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'tools.schema.json').write_text(json.dumps(tools_schema(m), indent=2, ensure_ascii=False), encoding='utf-8')
    (OUT / 'ipc.schema.json').write_text(json.dumps(ipc_schema(m), indent=2, ensure_ascii=False), encoding='utf-8')
    (OUT / 'permission_matrix.md').write_text(permission_matrix(m), encoding='utf-8')
    vt = voice_tools(m)
    (OUT / 'voice_tools.json').write_text(json.dumps(vt, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    ui = ROOT.parent / 'apps' / 'desktop' / 'src' / 'lib' / 'voice-tools.json'
    ui.write_text(json.dumps(vt, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    # v13.0 — the Skills page renders the real registry, never a hardcoded list.
    reg = tool_registry(m)
    (OUT / 'tool_registry.json').write_text(json.dumps(reg, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    ui_reg = ROOT.parent / 'apps' / 'desktop' / 'src' / 'lib' / 'tool-registry.json'
    ui_reg.write_text(json.dumps(reg, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f"tools.schema.json     {len(all_tools(m))} verbs")
    print(f"ipc.schema.json       {len(IPC_OPS)} ops on {len(m['ipc'])} channels")
    print(f"permission_matrix.md  {sum(1 for t in all_tools(m) if _verdict_approval(t['cls'], t['verb'])[1])} need approval")
    print(f"voice_tools.json      {len(vt)} curated voice tools: every ALLOW verb (R5 never)")

if __name__ == '__main__':
    main()
