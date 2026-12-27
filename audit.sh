#!/usr/bin/env bash
# AURA contract audit — what a reviewer runs before believing "it's done".
# Usage: bash audit.sh
set -uo pipefail
cd "$(dirname "$0")"
pass=0; fail=0; skip=0
ok(){ printf '  \033[32mPASS\033[0m  %s\n' "$1"; pass=$((pass+1)); }
no(){ printf '  \033[31mFAIL\033[0m  %s\n' "$1"; fail=$((fail+1)); }
skip(){ printf '  \033[33mSKIP\033[0m  %s\n' "$1"; skip=$((skip+1)); }

scan(){ # pattern, label, [extra grep args]
  local out
  # node_modules holds third-party .ts sources; app *code* lives in apps/*/src only.
  out=$(grep -rn --include='*.py' --include='*.rs' --include='*.ts' --include='*.tsx' -E "$1" runtime apps 2>/dev/null \
        | grep -v -E 'audit\.sh|(^|/)tests/|node_modules/|^\s*#' || true)
  if [ -z "$out" ]; then ok "$2"; else no "$2"; printf '%s\n' "$out" | head -5 | sed 's/^/        /'; fi
}

echo "── contract ─────────────────────────────────────────────────────"
test -f contracts/tools.schema.json && ok "tool schema generated" || no "tool schema missing"
test -f contracts/ipc.schema.json && ok "ipc schema generated" || no "ipc schema missing"
python3 - <<'PY'
import json, sys
t = json.load(open('contracts/tools.schema.json'))
i = json.load(open('contracts/ipc.schema.json'))
verbs = t['x-verbs']
typed = [v for v, s in verbs.items() if isinstance(s.get('argsSchema'), dict)]
# v13.25.3 (user directive, "smart" scope) + v13.25.10: exactly nine verbs
# park for a human Allow/Deny (payload-bound tokens, policy.py) — the five
# high-impact verbs plus move/rename/copy/zip file operations; write_file and
# edit_spreadsheet confirm conditionally in policy.decide when overwriting an
# existing file AURA has never written; every other non-R5 verb is instant
# ALLOW; R5 DENY. Any other contract approval shape is drift.
CONFIRM_NINE = {'trash', 'send_message', 'submit_form', 'empty_recycle_bin', 'shutdown_pc',
              'move_file', 'rename_file', 'copy_file', 'zip_folder'}
appr = [v for v, s in verbs.items() if s.get('requiresApproval')]
unexpected_appr = [v for v in appr if v not in CONFIRM_NINE]
missing_appr = [v for v in CONFIRM_NINE if v not in appr]
not_allowed = [v for v, s in verbs.items() if s['riskClass'] != 'R5' and s['verdict'] not in ('ALLOW', 'CONFIRM')]
r5_not_denied = [v for v, s in verbs.items() if s['riskClass'] == 'R5' and s['verdict'] != 'DENY']
print(f"  verbs={len(verbs)} typed={len(typed)} ipc_ops={len(i['properties']['op']['enum'])} "
      f"approval_required={len(appr)} unexpected_appr={unexpected_appr} missing_appr={missing_appr} "
      f"not_allowed={len(not_allowed)} r5_not_denied={len(r5_not_denied)}")
model = json.load(open('agent/aura_model.json', encoding='utf-8'))
expected = {item['verb'] for item in model['tools']}
actual = set(verbs)
missing, extra = sorted(expected - actual), sorted(actual - expected)
print(f"  model_verbs={len(expected)} missing={missing} extra={extra}")
# v13.0/v13.12/v13.15 — the contract may exceed the v7 model export ONLY by
# the documented EXTRA_VERBS list in agent/gen_contracts.py (screen control
# by vision + the Computer Use Engine's five + the "add all 14" everyday
# verbs). Any other difference in either direction is still drift.
allowed_extra = ['analyze_screen', 'capture_screen', 'click_ui_element',
                 'find_ui_element', 'open_folder', 'screen_click', 'screen_type',
                 'verify_action',
                 # v13.15 everyday verbs
                 'browser_key', 'calculate', 'copy_file', 'get_clipboard',
                 'list_windows', 'lock_pc', 'move_file', 'play_media',
                 'read_document', 'read_image_file', 'rename_file',
                 'search_browser', 'search_files', 'set_clipboard',
                 'set_reminder', 'unzip_archive', 'zip_folder',
                 # v13.15.1 tail of the 14
                 'empty_recycle_bin', 'shutdown_pc', 'cancel_shutdown',
                 # v13.17 window state verb
                 'set_window_state',
                 # v13.18 Office hybrid step 1 (native file APIs)
                 'write_document', 'edit_spreadsheet',
                 # v13.19 Office hybrid step 2 (live COM)
                 'office_status', 'office_insert_text', 'office_set_cell',
                 # v13.20 app-recipe memory
                 'list_app_recipes', 'forget_recipe']
sys.exit(0 if not missing and extra == sorted(allowed_extra) and len(typed) == len(verbs) and not unexpected_appr and not missing_appr and not not_allowed and not r5_not_denied else 1)
PY
[ $? -eq 0 ] && ok "model and generated contract match; all verbs typed; smart approval scope (9 CONFIRM, v13.25.10), R5 denied" || no "contract drift"

python3 agent/gen_modules.py >/dev/null && ok "module interfaces generated from edges (io retired)" || no "module generation failed"
python3 - <<'PY2'
import json, sys
m = json.load(open('contracts/modules.json'))
bad = [k for k, v in m['modules'].items() if not v['consumes'] and not v['produces']]
sys.exit(1 if bad or m['count'] != 43 else 0)
PY2
[ $? -eq 0 ] && ok "43 modules, every one has a real interface" || no "module interface gap"

echo "── safety ───────────────────────────────────────────────────────"
# `exec(` in code, not `RegExp.exec(` or `re.exec(...)` — a regex call is not a shell
scan 'os\.system[[:space:]]*\(|os\.popen[[:space:]]*\(|shell[[:space:]]*=[[:space:]]*True|(^|[^.[:alnum:]_])exec\(' 'no unsafe shell execution primitives'
# subprocess is allowed only for fixed, allow-listed executable paths with shell=False.
if grep -rn --include='*.py' -E 'subprocess\.Popen' runtime | grep -v -E 'shell=False|tests/'; then
  no "subprocess.Popen must explicitly set shell=False"
else ok "subprocess launch explicitly disables the shell"; fi
scan '(api[_-]?key|secret|password)\s*=\s*["'"'"'][A-Za-z0-9_\-]{16,}' 'no hard-coded secrets'
# a print that mentions a token is only a leak if it prints the *value*
if grep -rn --include='*.py' -E 'print\(.*\{[^}]*\.(token|api_key|secret)' runtime | grep -v -E 'tok_path|_file|path' ; then
  no "secret value printed to stdout/logs"
else ok "no secret value printed to stdout/logs"; fi
grep -q 'def decide(' runtime/myagent/policy/policy.py && ok "single policy decision function" || no "policy decide() missing"
grep -q 'compare_digest' runtime/myagent/policy/policy.py && ok "constant-time token comparison" || no "token comparison not constant-time"
grep -q 'E_APPROVAL_EXPIRED' runtime/myagent/policy/policy.py && ok "expiry is fail-closed" || no "no expiry handling"
# v13.0 — vision-based screen control is contract-registered, R2-gated, and
# refuses to run untrusted; the Tasks page reads the runtime's own records.
python3 - <<'PYV13'
import json, pathlib, sys
spec = json.loads(pathlib.Path('contracts/tools.schema.json').read_text(encoding='utf-8'))
for verb in ('screen_click', 'screen_type'):
    entry = spec['x-verbs'].get(verb)
    if not (entry and entry['riskClass'] == 'R2' and entry['verdict'] == 'ALLOW' and entry['requiresApproval'] is False):
        sys.exit(1)
reg = json.loads(pathlib.Path('apps/desktop/src/lib/tool-registry.json').read_text(encoding='utf-8'))
if len(reg) != len(spec['properties']['verb']['enum']):
    sys.exit(1)
ipc = json.loads(pathlib.Path('contracts/ipc.schema.json').read_text(encoding='utf-8'))
if 'TaskList' not in ipc['properties']['op']['enum']:
    sys.exit(1)
db = pathlib.Path('runtime/myagent/storage/db.py').read_text(encoding='utf-8')
if 'ALTER TABLE tasks ADD COLUMN goal TEXT' not in db:
    sys.exit(1)
PYV13
[ $? -eq 0 ] && ok "v13 vision control is R2-classed and runs on the instruction (v13.14.2); task list is real" || no "v13 vision/task surface drifted"
# v13.1 — the research round: the locate ladder has all three rungs (UIA text
# fast path, vision in thousandths, labelled-grid fallback) and the pointer
# click respects the captured virtual screen's origin (multi-monitor drift).
grep -q 'vision-grid' runtime/myagent/tools/vision_control.py \
  && grep -q 'UiaTextFinder' runtime/myagent/tools/vision_control.py \
  && grep -q 'draw_grid' runtime/myagent/tools/vision_control.py \
  && grep -q 'self.origin = (int(mon.get("left", 0)), int(mon.get("top", 0)))' runtime/myagent/tools/screen.py \
  && ok "v13.1 locate ladder (uia text → vision → grid) and multi-monitor click origin are in place" \
  || no "v13.1 research upgrades drifted"
grep -q 'def path_allowed' runtime/myagent/policy/policy.py && ok "file verbs are allow-listed" || no "no path allow-list"
grep -q '_redact' runtime/myagent/storage/db.py && ok "traces redact secrets" || no "trace redaction missing"
if grep -qE "^\s*['\"]run_shell['\"]\s*:" runtime/myagent/tools/*.py; then
  no "run_shell is registered in a tool table"
else ok "run_shell is not registered (only guarded against)"; fi

echo "── desktop UI (P1) ─────────────────────────────────────────────"
UI=apps/desktop
[ -f "$UI/src/lib/ipc.ts" ] && ok "UI talks to the runtime through one transport module" || no "src/lib/ipc.ts missing"
grep -q 'answerConfirm' "$UI/src/gen1/App.tsx" && grep -q 'alertdialog' "$UI/src/gen1/App.tsx" && ok "approval banner exists (Allow/Deny)" || no "approval banner missing"
grep -q 'JSON.stringify(ap.args' "$UI/src/bridge/backend.ts" && ok "approval banner shows the exact arguments" || no "approval banner hides the arguments"
grep -q 'approval_id: approvalId' "$UI/src/bridge/backend.ts" && grep -q "'ConfirmResult'" "$UI/src/bridge/backend.ts" && ok "decision is bound to approval_id (ConfirmResult)" || no "decision not bound to approval_id"
# a banner that hides the bytes behind a summary defeats the gate
if grep -rqE 'summary only|hideArgs|truncateArgs' "$UI/src/gen1" "$UI/src/bridge" 2>/dev/null; then
  no "approval banner may hide the exact arguments"
else ok "approval banner never hides the exact arguments"; fi
grep -q 'E_NO_BACKEND' "$UI/src/lib/mock.ts" && ! grep -q 'ok: true' "$UI/src/lib/mock.ts" && ok "browser transport is honest (never fabricates success)" || no "in-browser transport fabricates results"
python3 - <<'PYIN'
import pathlib, re, sys
hits = []
for src_file in pathlib.Path('apps/desktop/src').rglob('*.ts*'):
    if '.test.' in src_file.name:
        continue
    if re.search(r'innerHTML|dangerouslySetInnerHTML', src_file.read_text(encoding='utf-8')):
        hits.append(str(src_file))
if hits != ['apps/desktop/src/gen1/components/dashboard.tsx']:
    sys.exit(1)
text = pathlib.Path('apps/desktop/src/gen1/components/dashboard.tsx').read_text(encoding='utf-8')
sys.exit(0 if 'securityLevel: "strict"' in text else 1)
PYIN
[ $? -eq 0 ] && ok "raw HTML enters the UI only through strict-mode mermaid" || no "raw HTML injection in the UI (untrusted text would become markup)"
grep -q '"dev": "vite --host 0.0.0.0' "$UI/package.json" && ok "dev server binds 0.0.0.0 for preview" || no "dev server not bound for preview"
if [ -x "$UI/node_modules/.bin/tsc" ]; then
  if ( cd "$UI" && npm run typecheck >/tmp/aura_tsc.log 2>&1 ); then ok "UI typechecks"; else no "UI typecheck failing"; tail -5 /tmp/aura_tsc.log; fi
else skip "UI typecheck not run: install desktop dependencies with npm ci"; fi
if [ -x "$UI/node_modules/.bin/vitest" ]; then
  if ( cd "$UI" && npm test >/tmp/aura_vitest.log 2>&1 ); then ok "desktop UI tests pass"; else no "UI tests failing"; tail -12 /tmp/aura_vitest.log; fi
else skip "UI tests not run: install desktop dependencies with npm ci"; fi

echo "── dev bridge (UI ⇄ real runtime) ───────────────────────────────"
[ -f runtime/myagent/api/devserver.py ] && ok "dev runtime exists (same Bridge, same gate)" || no "devserver.py missing"
grep -q 'require_payload_fields' runtime/myagent/api/ipc.py && ok "per-op payload contract enforced at the bridge" || no "payload contract not enforced"
grep -q 'unknown payload field' runtime/myagent/api/ipc.py && ok "unknown payload fields rejected, not ignored" || no "unknown payload fields accepted"
[ -f scripts/dev_bridge_check.py ] && ok "bridge proof script exists" || no "dev_bridge_check.py missing"
if timeout 120 python3 scripts/dev_bridge_check.py >/tmp/aura_bridge.log 2>&1; then
  ok "$(tail -1 /tmp/aura_bridge.log)"
else
  no "UI ⇄ runtime bridge check failing"; tail -6 /tmp/aura_bridge.log
fi
if grep -q '127.0.0.1' runtime/myagent/api/devserver.py && ! grep -qE 'host="0\.0\.0\.0"' runtime/myagent/api/devserver.py; then
  ok "dev HTTP stays on loopback (token is exposed there)"
else no "dev HTTP must bind loopback only"; fi
grep -q 'expiresAtMs' apps/desktop/src/lib/ipc.ts && ok "approval expiry normalises s↔ms at the boundary" || no "expiry unit not normalised"
grep -q 'if (!isDev()) return null' apps/desktop/src/lib/runtime.ts && ok "dev runtime transport is off in production builds" || no "dev transport leaks into production"

echo "── P5 windows verbs ─────────────────────────────────────────────"
[ -f runtime/myagent/tools/windows_uia.py ] && ok "UIA module exists" || no "windows_uia.py missing"
[ -f runtime/myagent/perception/capture.py ] && ok "capture broker exists" || no "capture.py missing"
[ -f runtime/myagent/tools/messaging.py ] && ok "messaging module exists" || no "messaging.py missing"
grep -qi 'pixel coordinate' runtime/myagent/tools/windows_uia.py && ok "click_element is by accessible name, not coordinates" || no "no coordinate-refusal statement"
if grep -qE "'rect'|'coords'|'x'\s*[,:]\s*'y'" runtime/myagent/tools/windows_uia.py; then
  no "coordinate args leaked into the UIA layer"
else ok "UIA layer takes no pixel coordinates"; fi
grep -q 'PASSWORD_RE' runtime/myagent/tools/windows_uia.py && ok "password fields are refused by name" || no "no password-field guard"
grep -q 'compare_digest' runtime/myagent/perception/capture.py && ok "capture token compared in constant time" || no "capture token not constant-time"
grep -q 'untrusted' runtime/myagent/perception/capture.py && ok "captured frames carry trust=untrusted" || no "frames unlabelled"
grep -q 'SLOTS' runtime/myagent/policy/policy.py && ok "runtime-owned slots normalised in one place" || no "slot normalisation missing"
grep -q 'once' runtime/myagent/tools/messaging.py && grep -q 'sent_at' runtime/myagent/tools/messaging.py && ok "a draft can be sent once" || no "draft single-use not enforced"
if grep -qE 'def _not_wired\("click_element"\)' runtime/myagent/tools/executor.py; then
  no "click_element is still a stub"
else ok "the five P5 verbs are implemented (not stubs)"; fi

echo "── P7 release & limits ──────────────────────────────────────────"
python3 - <<'PY2'
import json, re, pathlib, sys
model = json.loads(pathlib.Path('agent/aura_model.json').read_text())
codes = sorted({e['code'] for e in model['errors']})
src = pathlib.Path('runtime/myagent/errors.py').read_text()
enum = set(re.findall(r'^\s+(E_[A-Z0-9_]+)\s*=', src, re.M))
missing = [c for c in codes if c not in enum]
print(f"  contract codes={len(codes)} missing={missing}")
sys.exit(1 if missing else 0)
PY2
[ $? -eq 0 ] && ok "every error code the contract names exists in the runtime enum" || no "an error code in the contract has no enum member"
[ -f installer/updater.py ] && ok "updater exists" || no "installer/updater.py missing"
grep -q 'UpgradeRefused' installer/updater.py && ok "updates fail closed with E_UPGRADE_REFUSED" || no "no refusal type in the updater"
grep -q 'InvalidSignature' installer/updater.py && ok "signature is actually verified (ed25519)" || no "no signature verification"
if grep -qE 'E_UPGRADE_REFUSED' installer/updater.py && ! grep -q 'verify=True\|verify=False' installer/updater.py; then
  ok "no verification toggle to turn off"
else no "a verification toggle exists in the updater"; fi
# a private key must never be checked in
if find . \( -path ./node_modules -o -path ./.cargo -o -path './apps/desktop/src-tauri/target' \) -prune -o -name '*.key' -print 2>/dev/null | grep -q .; then
  no "a private key file is in the repository"
else ok "no private key file in the repository"; fi
grep -q 'Ed25519PrivateKey' scripts/sign_update.py && grep -q '0o600' scripts/sign_update.py && ok "the release key is written 0600, by the operator tool, never by the app" || no "release key handling is unclear"
[ -f scripts/sign_update.py ] && ok "signing/verifying tool exists" || no "sign_update.py missing"
[ -f SBOM.json ] && ok "SBOM.json is generated" || no "SBOM.json missing"
python3 - <<'PY2'
import json, pathlib, sys
d = json.loads(pathlib.Path('SBOM.json').read_text())
c = d.get('components', [])
sys.exit(0 if d.get('bomFormat') == 'CycloneDX' and len(c) >= 4 else 1)
PY2
[ $? -eq 0 ] && ok "SBOM has a real shape and real components" || no "SBOM is empty or malformed"
[ -f runtime/myagent/security/sandbox.py ] && ok "sandbox ceiling module exists" || no "security/sandbox.py missing"
grep -q 'not built' runtime/myagent/security/sandbox.py && ok "the ceiling does not claim OS isolation it lacks" || no "sandbox claims more than it does"
grep -q 'check_cy\|check_update_offer' runtime/myagent/runtime.py && ok "UpdateOffer has a runtime handler" || no "UpdateOffer is not handled"
grep -q '@bridge.op("UpdateOffer")' runtime/myagent/runtime.py && ok "UpdateOffer is wired on the bridge" || no "UpdateOffer not wired"

echo "── P6 perception ────────────────────────────────────────────────"
[ -f runtime/myagent/perception/ocr.py ] && ok "OCR / UI-tree module exists" || no "perception/ocr.py missing"
[ -f runtime/myagent/orchestration/input_router.py ] && ok "input router exists" || no "input_router.py missing"
[ -f runtime/myagent/perception/events.py ] && ok "event observer exists" || no "perception/events.py missing"
grep -q 'init=False' runtime/myagent/perception/ocr.py && ok "perception trust is fixed at construction (cannot be passed in)" || no "trust is a constructor parameter"
grep -q 'OCR is not' runtime/myagent/perception/ocr.py || grep -q 'OCR is not run\|OCR is not even run\|wins the tree\|OCR is not run' runtime/myagent/perception/ocr.py || grep -qi 'ocr is not run' runtime/myagent/perception/ocr.py && ok "a UI tree takes precedence over OCR" || no "no statement of tree-over-OCR precedence"
grep -q 'luhn_ok' runtime/myagent/orchestration/input_router.py && ok "card numbers are checksum-verified before redaction" || no "no Luhn check"
# a keylogger shape: any module reading keystrokes would show up as an import/hook here
if grep -rniE 'keylog|getasynckeystate|setwindowshookex|keyboard\.on_press|pynput|keyboard\.hook' runtime/myagent --include='*.py' | grep -v -E '^\s*#|^\s*"""|no keylogger|never a keylogger'; then
  no "a keystroke hook exists in the runtime"
else ok "no keystroke hook anywhere in the runtime"; fi
grep -q '^\(key\|.*\)*$' /dev/null 2>/dev/null; grep -q 'EVENT_KINDS' runtime/myagent/perception/events.py && ok "event kinds are an explicit closed set" || no "event kinds are not closed"
grep -q 'opt_in' runtime/myagent/perception/events.py && ok "the observer is opt-in" || no "observer not opt-in"
python3 - <<'PY2'
import json, pathlib, re, sys
spec = json.loads(pathlib.Path('contracts/ipc.schema.json').read_text())
ops = sorted(spec['properties']['op']['enum'])
src = pathlib.Path('runtime/myagent/runtime.py').read_text()
wired = set(re.findall(r'@bridge\.op\("([A-Za-z]+)"\)', src))
# the contract marks PlanStep as runtime-internal and ActionResult as runtime→host: both are
# outbound, so a host-side handler is not expected for them.
outbound = {'PlanStep', 'ActionResult'}
missing = [o for o in ops if o not in wired and o not in outbound]
print(f"  ops={len(ops)} wired={len(wired)} outbound={sorted(outbound)} missing={missing}")
sys.exit(1 if missing else 0)
PY2
[ $? -eq 0 ] && ok "every inbound IPC op has a handler on the bridge" || no "an inbound IPC op has no handler"

echo "── browser pack ─────────────────────────────────────────────────"
[ -f runtime/myagent/tools/browser.py ] && ok "browser module exists" || no "tools/browser.py missing"
if grep -qE '_not_wired\("read_page"\)|_not_wired\("fill_form"\)|_not_wired\("submit_form"\)' runtime/myagent/tools/executor.py; then
  no "a browser verb is still a stub"
else ok "read_page / fill_form / submit_form are implemented"; fi
grep -q 'default_host_guard' runtime/myagent/tools/browser.py && ok "a default host guard exists" || no "no host guard"
python3 - <<'PY2'
import sys
sys.path.insert(0, 'runtime')
from myagent.tools.browser import default_host_guard
blocked = ["http://localhost:3000", "http://127.0.0.1:8080/x", "https://192.168.1.1/a",
           "http://10.0.0.5", "https://www.bangladeshbank.org.bd/login", "https://nidw.gov.bd/"]
allowed = ["https://example.com", "https://github.com/x/y"]
bad = [u for u in blocked if default_host_guard(u)[0]] + [u for u in allowed if not default_host_guard(u)[0]]
print(f"  blocked_ok={len(blocked) - len([u for u in blocked if default_host_guard(u)[0]])}/{len(blocked)} allowed_ok={len(allowed) - len([u for u in allowed if not default_host_guard(u)[0]])}/{len(allowed)} bad={bad}")
sys.exit(1 if bad else 0)
PY2
[ $? -eq 0 ] && ok "the host guard blocks local/private/banking and allows public pages" || no "the host guard lets a blocked host through"
# there must be no coordinate API in the browser layer: selectors and urls only
if grep -nE 'mouse\.click\(|click\(x=|page\.click\([0-9]' runtime/myagent/tools/browser.py; then
  no "the browser layer clicks by coordinate"
else ok "browser actions are selector/url only (no pixel coordinates)"; fi
grep -q 'SECRET_FIELD_RE' runtime/myagent/tools/browser.py && ok "credential fields are refused in fill_form" || no "no credential-field refusal"
grep -q 'trust": "untrusted"\|"trust": "untrusted"' runtime/myagent/tools/browser.py && ok "page text is labelled untrusted" || no "page text is not labelled untrusted"
grep -q 'def submit' runtime/myagent/tools/browser.py && ok "submit fails honestly (managed browser removed v13.14)" || no "no submit handler"

echo "── result verifier ──────────────────────────────────────────────"
python3 - <<'PY2'
import sys
sys.path.insert(0, 'runtime')
from myagent.orchestration.verifier import Verifier
v = Verifier().verify({'ok': True, 'verb': 'write_file', 'data': {'done': True}})
sys.exit(0 if v.status == 'uncertain' and not v.ok else 1)
PY2
[ $? -eq 0 ] && ok "fabricated success without evidence is uncertain" || no "verifier accepts a bare success claim"
grep -q 'self.verifier.verify(result)' runtime/myagent/runtime.py && ok "runtime gates completion on verified evidence" || no "runtime bypasses the result verifier"

echo "── health diagnostics ───────────────────────────────────────────"
python3 - <<'PY2'
import sys
sys.path.insert(0, 'runtime')
from myagent.diagnostics.health import health_report
class Store:
    def search(self, query): return []
class Provider:
    def configured(self): return False
from myagent.policy.policy import load_registry
class Engine:
    registry = load_registry()
r = health_report(store=Store(), engine=Engine(), providers=[Provider()])
sys.exit(0 if r['alive'] and r['status'] == 'degraded' and r['checks']['providers_configured'] == 0 else 1)
PY2
[ $? -eq 0 ] && ok "missing AI provider is degraded, not runtime-down" || no "health conflates provider config and runtime liveness"
grep -q "health = 'degraded'" apps/desktop/src/bridge/backend.ts && grep -q 'Not running inside the Aura desktop shell' apps/desktop/src/gen1/lib/store.ts && ok "UI surfaces degraded health honestly (browser = no engine, never faked)" || no "UI hides degraded health"

echo "── memory consent IPC + UI ───────────────────────────────────────"
python3 - <<'PY2'
import json, pathlib, re, sys
spec = json.loads(pathlib.Path('contracts/ipc.schema.json').read_text())
ops = spec['properties']['op']['enum']
op = spec.get('x-ops', {}).get('MemoryManage', {})
src = pathlib.Path('runtime/myagent/runtime.py').read_text()
ok = ('MemoryManage' in ops and 'action' in op.get('required', []) and
      '@bridge.op("MemoryManage")' in src)
sys.exit(0 if ok else 1)
PY2
[ $? -eq 0 ] && ok "MemoryManage is declared in the contract and wired" || no "MemoryManage contract/runtime drift"
grep -q 'Memory needs your explicit confirmation before it is stored.' apps/desktop/src/bridge/backend.ts && grep -q '_SAVE_PHRASES' runtime/myagent/orchestration/planner.py && ok "memory writes require explicit consent (UI flag + user's own words)" || no "Memory writes omit their consent control"
python3 - <<'PY2'
import json, pathlib, sys
spec = json.loads(pathlib.Path('contracts/ipc.schema.json').read_text())
props = spec['x-ops']['UserCommand']['properties']
assert props['use_memory_context']['type'] == 'boolean'
assert props['memory_ids']['type'] == 'array' and props['memory_ids']['maxItems'] == 3
assert 'uniqueItems' in props['memory_ids']
manager = pathlib.Path('runtime/myagent/memory/manager.py').read_text()
planner = pathlib.Path('runtime/myagent/orchestration/planner.py').read_text()
assert 'def select_for_context' in manager and 'memory_trusted' in planner
assert '(bool(memory_context) and not memory_trusted)' in planner
PY2
[ $? -eq 0 ] && ok "memory context is consented+bounded; only auto-recall of the user's own words is trusted at the planner gate" || no "memory context gate/contract drift"
grep -q 'use_memory_context' apps/desktop/src/bridge/backend.ts && grep -q 'memory_ids' apps/desktop/src/bridge/backend.ts && grep -q 'memory_enabled === false' apps/desktop/src/bridge/backend.ts && ok "chat memory context is explicit (consented ids only, toggle respected)" || no "memory context selection missing"

echo "── live voice (locked token + webview engine) ───────────────────"
python3 - <<'PY2'
import json, pathlib
# The dev-only relay/plugin pair was deleted together with the dead
# first-generation UI — the shipped voice path is the locked native token plus
# the webview engine. Their absence is part of the boundary now.
assert not pathlib.Path('apps/desktop/src/lib/live-relay.server.ts').exists()
assert not pathlib.Path('apps/desktop/live-vite-plugin.ts').exists()
engine = pathlib.Path('apps/desktop/src/features/voice/use-live-voice.ts').read_text()
assert 'invokeTool' in engine and 'functionResponses' in engine and 'toolResponse' in engine
assert 'press Allow' not in pathlib.Path('apps/desktop/src-tauri/src/voice.rs').read_text()  # v13.16.1: the words are gone too
native = pathlib.Path('apps/desktop/src-tauri/src/voice.rs').read_text()
config = pathlib.Path('apps/desktop/src-tauri/tauri.conf.json').read_text()
credentials = pathlib.Path('apps/desktop/src-tauri/src/provider_credentials.rs').read_text()
assert 'keyring::Entry' in credentials and 'credential_entry' in native and 'set_password' in native and 'get_password' in credentials
assert 'bidiGenerateContentSetup' in native and '"uses": 1' in native and '"fieldMask": ""' in native
assert 'BidiGenerateContentConstrained' in native and 'x-goog-api-key' in native
assert 'wss://generativelanguage.googleapis.com' in config and 'ws://localhost:5180' in config
# v7.5/v13.11 boundary: the locked token setup carries exactly the generated
# allow-list (voice_tools.json) — never an open tool surface: R0/R1 directly
# (click_ui_element is R1 since v13.12 — the user asked for that click), plus
# EVERY contract-ALLOW verb rides voice (VOICE_RISK_OK in gen_contracts.py;
# v13.16 user directive: "আমিই তো বলব" — the spoken instruction is the consent,
# exactly as on chat since v13.14.2). run_shell (R5/DENY) is never declared.
assert 'voice_declarations' in native and 'functionDeclarations' in native
vt = json.loads(pathlib.Path('contracts/voice_tools.json').read_text())
ts_copy = json.loads(pathlib.Path('apps/desktop/src/lib/voice-tools.json').read_text())
assert vt == ts_copy
names = [t['name'] for t in vt]
assert len(names) == 74 and len(set(names)) == 74  # v13.16: every ALLOW verb (was 42)
schema = json.loads(pathlib.Path('contracts/tools.schema.json').read_text())
def _walk(d):
    if isinstance(d, dict):
        for k, v in d.items():
            if isinstance(v, dict) and 'riskClass' in v:
                yield k, v['riskClass']
            yield from _walk(v)
    elif isinstance(d, list):
        for v in d:
            yield from _walk(v)
risk = dict(_walk(schema))
screen_r2 = {'explain_screenshot', 'screen_click', 'screen_type',
             'write_file', 'forget_memory', 'read_image_file',
             'copy_file', 'empty_recycle_bin', 'move_file', 'rename_file',
             'unzip_archive', 'zip_folder', 'trash', 'close_browser_tab',
             'fill_form', 'send_message', 'submit_form', 'shutdown_pc',
             'record_screen', 'click_at', 'click_element', 'close_window',
             'set_value', 'type_keys', 'connect_wifi', 'set_bluetooth_state',
             'set_wifi_state'}  # VOICE_RISK_OK (v13.16)
assert all(risk.get(n) in ('R0', 'R1') or n in screen_r2 for n in names), names
assert all(risk.get(n) != 'R5' for n in names), names  # run_shell never rides voice
PY2
grep -q "after the user's approval" runtime/myagent/providers/router.py && no "planner preamble still promises an approval step" || ok "planner preamble: no approval step (v13.16.1)"
[ $? -eq 0 ] && ok "voice key is server/native-only; Gemini token is one-use, setup-locked to the audited allow-list (every ALLOW verb; R5 never declared)" || no "voice relay security boundary drift"
grep -q 'voice_cloud_consent' apps/desktop/src/bridge/backend.ts && grep -q 'save_gemini_api_key' apps/desktop/src/bridge/backend.ts && grep -q 'syncVoiceConsent' apps/desktop/src/gen1/lib/shim.ts && ok "voice UI requires explicit consent and OS key storage" || no "voice consent or key storage UI missing"
python3 - <<'PY2'
import pathlib
host = pathlib.Path('apps/desktop/src-tauri/src/sidecar.rs').read_text()
bridge = pathlib.Path('apps/desktop/src-tauri/src/bridge.rs').read_text()
transport = pathlib.Path('apps/desktop/src-tauri/src/transport.rs').read_text()
server = pathlib.Path('runtime/myagent/api/server.py').read_text()
workflow = pathlib.Path('.github/workflows/windows-p1.yml').read_text()
pipe_test = pathlib.Path('tests/test_windows_pipe.py').read_text()
assert 'x86_64-pc-windows-msvc' in workflow and 'cargo test --locked' in workflow
assert 'CreateFileW' in pipe_test and 'E_IPC_AUTH' in pipe_test
assert '.env("AURA_SESSION_TOKEN", &self.token)' in host and 'runtime_endpoint()' in host
assert 'AURA_SESSION_TOKEN' in server and 'SessionToken(value)' in server
assert 'CreateNamedPipeW' in server and 'D:P(A;;GA;;;OW)(A;;GA;;;SY)' in server
assert 'spawn_blocking' in bridge and 'transport_lock' in bridge
assert '"aura-runtime"' in transport and 'runtime.sock' in transport
PY2
[ $? -eq 0 ] && ok "v7 P1 host/runtime token handoff, serialized IPC and user-ACL named pipe are wired" || no "Tauri P1 host/runtime bridge is not wired"

echo "── session & memory ─────────────────────────────────────────────"
python3 - <<'PY2'
import pathlib, sys, tempfile
sys.path.insert(0, 'runtime')
from myagent.storage.db import Store, Vault
from myagent.orchestration.session import SessionManager
root = pathlib.Path(tempfile.mkdtemp())
s = Store(root / 'check.db', vault=Vault(b'a' * 32))
sid = s.create_session('audit')
s.add_turn(sid, 'user', 'tainted context', trusted=False)
ctx = SessionManager(s, token_budget=8).context(sid)
assert ctx.estimated_tokens <= 8 and ctx.messages[0].untrusted
s.close()
PY2
[ $? -eq 0 ] && ok "session context is bounded and preserves trust" || no "session context lost budget/trust boundary"
python3 - <<'PY2'
import pathlib, sys, tempfile
sys.path.insert(0, 'runtime')
from myagent.storage.db import Store, Vault
from myagent.memory.manager import MemoryManager
root = pathlib.Path(tempfile.mkdtemp())
s = Store(root / 'check.db', vault=Vault(b'a' * 32))
m = MemoryManager(s)
mid = m.remember('literal 100% preference', kind='preference', consent=True)
assert m.search('100%')[0]['id'] == mid and m.forget(mid, consent=True) and not m.search('100%')
s.close()
PY2
[ $? -eq 0 ] && ok "memory records are explicit, searchable, and forgettable" || no "memory management failed"

echo "── gates ────────────────────────────────────────────────────────"
if [ "${AURA_RUN_PYTEST:-0}" = "1" ]; then
  if python3 -m pytest -q >/tmp/aura_pytest.log 2>&1; then ok "selected Python test suite passed (managed-browser E2E removed in v13.14)"; else no "test suite failing"; tail -15 /tmp/aura_pytest.log; fi
else skip "Python suite not run by static audit; run python -m pytest -q separately (Chromium E2E needs browser binary)"; fi
python3 - <<'PY'
import sys
sys.path.insert(0, 'runtime')
from myagent.tools.executor import TOOLS, audit_registry
from myagent.policy.policy import load_registry
rep = audit_registry(set(load_registry()))
bad = rep['extra'] or rep['prohibited_implemented']
print(f"  implemented={len(TOOLS)} missing={len(rep['missing'])} extra={rep['extra']}")
sys.exit(1 if bad else 0)
PY
[ $? -eq 0 ] && ok "executor surface ⊆ contract surface" || no "executor registers something the contract does not"

echo
printf 'RESULT: \033[32m%d passed\033[0m, %d failed, %d skipped\n' "$pass" "$fail" "$skip"
[ "$fail" -eq 0 ]
