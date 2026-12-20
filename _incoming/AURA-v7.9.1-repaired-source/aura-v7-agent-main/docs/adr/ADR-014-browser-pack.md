# ADR-014 — The browser pack: a page is untrusted data, a form is a typed payload

**Status:** accepted · implemented in `runtime/myagent/tools/browser.py` (20 tests in
`tests/test_browser.py`)

## Context

`read_page`, `fill_form` and `submit_form` were the last three of the 13 executable contract
verbs still declared-only. They are the only verbs whose input is a whole web page, which is
attacker-controlled text, and whose output can be a real-world side effect (a submitted form is
gone for good). Both directions needed a rule, not a hope.

## Decision

1. **The host guard runs before the network.** `read_page(url)` validates `http(s)` and then
   refuses loopback, RFC1918, link-local and bank/gov hosts with `E_SCOPE_DENIED` — no socket is
   opened. The guard is a plain function (`host_guard(url) -> (bool, str)`) injected into
   `Browser`; the default is the production policy, and the dev server's
   `--allow-local-hosts` is the only thing that relaxes it, only for local demos.
2. **Page text is returned as data.** `read_page` returns `trust: "untrusted"`, bounded to
   12 000 characters with `truncated` flagged, and `<script>/<style>/<noscript>` removed before
   the text is read. Nothing in the runtime interprets that text as an instruction.
3. **`fill_form` fills and verifies, and never submits.** Values are read back from the DOM; if
   any value did not stick the tool fails (`E_TOOL_FAILED`) instead of reporting a fill that is
   not there. More than 40 fields → `E_PAYLOAD_TOO_LARGE`. A field whose name looks like a
   credential, or a value that looks like one, is refused with `E_POLICY_DENY` — the agent does
   not type passwords. The result is a `FormMap` with a deterministic `form_id`
   (`form_` + `sha256(selector|k=v…)[:10]`), which is what approval binds to.
4. **`submit_form` is a separate R4 step.** It only accepts a `form_id` that `fill_form`
   produced in this session (`E_SCOPE_DENIED` otherwise), one submit per form
   (`E_APPROVAL_MISMATCH`), and the page must actually print a confirmation — otherwise the tool
   fails rather than claiming a submit. The click is wrapped in `expect_navigation` so the
   result is read after the page has answered, not before.
5. **Playwright runs on one worker thread.** The runtime calls tools from inside its asyncio
   loop and Playwright's sync API refuses to run there. A single daemon thread owns
   `sync_playwright`, the browser and the page; callers queue jobs and get typed `ToolFailed`
   errors back. This kept the simpler sync API and removed the failure.
6. **A plan is one intention, so mixed plans run in order.** A plan like
   `[read_page (ALLOW), fill_form (CONFIRM), submit_form (CONFIRM)]` is executed as: the ALLOW
   prefix runs when the human approves the first step that follows it, then one card per
   CONFIRM step. The state machine gained one declared arrow, `executing → awaiting_approval`,
   recorded in `task.CONTRACT_EXTENSIONS` — without it, the second "yes" met a `completed` task
   and raised out of the IPC handler.

## Consequences

- Unit tests drive a deterministic fake backend (refusals, read-back mismatch, one-submit,
  cross-form approval); one test drives headless Chromium against a local HTTP page served in
  the test and asserts the confirmation `ORD-123456`. `audit.sh` probes the host guard
  (6 blocked / 2 allowed) and greps for coordinate clicks, which do not exist here.
- The UI shows the ALLOW evidence and each approved step, and the card step counter is the
  plan's (1/2, 2/2) rather than the filtered list's.
- Not built here: CAPTCHA solving, file uploads, cookies/logins, multi-page flows across
  navigations. `fill_form`'s selector is whatever the caller passes; there is no automatic
  form discovery.

## What would force a revisit

A second browser backend (an installed Chrome via CDP, or a host-provided automation bridge)
must satisfy the same `BrowserBackend` protocol — `read`/`fill`/`submit` — so the guard, the
read-back rule and the one-submit rule stay in `Browser`, not in the backend.
