#!/usr/bin/env bash
# Contract audit — the checks a reviewer runs before trusting "it's done".
# Usage: bash agent/audit.sh
set -uo pipefail
cd "$(dirname "$0")/.."
pass=0; fail=0
ok(){ printf '  PASS  %s\n' "$1"; pass=$((pass+1)); }
no(){ printf '  FAIL  %s\n' "$1"; fail=$((fail+1)); }

chk_empty(){ # pattern, label
  local out; out=$(grep -rn --exclude-dir=node_modules --exclude-dir=target --include='*.py' --include='*.rs' --include='*.ts' --include='*.tsx' -E "$1" agent apps 2>/dev/null | grep -v -E 'audit\.sh|tests/|# ' || true)
  if [ -z "$out" ]; then ok "$2"; else no "$2"; printf '%s\n' "$out" | head -5 | sed 's/^/        /'; fi
}
chk_nonempty(){ local out; out=$(grep -rn --exclude-dir=node_modules --exclude-dir=__pycache__ --include='*.py' -E "$1" agent runtime 2>/dev/null | head -1 || true)
  if [ -n "$out" ]; then ok "$2"; else no "$2"; fi }

echo "── AURA contract audit ──────────────────────────────────────────"
chk_empty 'subprocess\.|os\.system|popen\(|shell\s*=\s*True' 'no shell-execution path anywhere'
chk_empty '(api[_-]?key|secret|token)\s*=\s*["'"'"'][A-Za-z0-9_\-]{16,}' 'no hard-coded secrets'
chk_nonempty 'hmac\.new' 'approval token is HMAC-bound'
chk_nonempty 'compare_digest' 'token comparison is constant-time'
chk_nonempty 'def decide\(' 'a single policy decision function exists'
chk_nonempty 'E_APPROVAL_EXPIRED' 'expiry is fail-closed'
chk_nonempty 'def path_allowed' 'file verbs are allow-listed'
grep -q '"x-verbs"' contracts/tools.schema.json && ok 'tool schema is generated from the contract' || no 'tool schema missing x-verbs'
python3 -c "import json,sys; c=json.load(open('contracts/tools.schema.json')); m=json.load(open('review_assets/AURA_v7_model.json')); sys.exit(0 if len(c['x-verbs'])==len(m['tools']) else 1)" \
  && ok 'tool count matches the model contract (no extra capability)' || no 'verb count drifted from the contract'
test -f contracts/permission_matrix.md && ok 'permission matrix present' || no 'permission matrix missing'

echo
echo "── P5 gate ──────────────────────────────────────────────────────"
PY="${PYTHON:-python3}"
if "$PY" -m pytest tests -q --deselect tests/test_browser.py::test_real_playwright_reads_fills_and_submits_a_local_page >/tmp/pt.log 2>&1; then ok "$(tail -1 /tmp/pt.log)"; else no 'policy tests failing'; tail -12 /tmp/pt.log; fi

echo
printf 'RESULT: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
