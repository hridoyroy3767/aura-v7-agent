# Release checklist, SLOs, and rollback (P7)

Everything a release of AURA Windows needs, in order. CI does the first four items
on every build; a human does the rest.

## Release checklist

1. **Required checks green.** `windows-p1` (MSVC build, full Python suite incl. the
   real UIA/OCR provider tests, native Rust tests) must be green on the commit being
   released.
2. **SBOM fresh.** `python scripts/gen_sbom.py > SBOM.json` after any dependency or
   import change; CI fails if it is stale.
3. **MSI e2e green.** The `windows-installer` run for that commit must show
   `Verify MSI installs and uninstalls silently (P7)` passing — the artifact was
   really installed and removed on a clean Windows runner.
4. **Dependency advisory review** (see below) — no known-vulnerable pinned version.
5. **Version bump + notes.** Update the version the updater checks, and write the
   release notes from the merged PRs.
6. **Signing (optional but recommended).** If the two signing secrets are
   configured (see below), the workflow signs the MSI with `signtool` (SHA-256 +
   RFC 3161 timestamp) and verifies the signature before upload. Without the
   secrets the step prints a skip line and the unsigned MSI ships — never a red
   build, never a silent fake.
7. **Download the shipped artifact** from the `Build Windows installer` run of the
   release commit (the run page links the `AURA-Windows-MSI` artifact).
8. **Post-release sanity.** Install the artifact, run one memory export, one
   policy test (the dashboard shows live values).

### Signing setup (one time, repository secrets)

| Secret | Contents |
| --- | --- |
| `RELEASE_SIGNING_CERT` | The `.pfx` signing certificate, base64-encoded (`[Convert]::ToBase64String([IO.File]::ReadAllBytes('cert.pfx'))`) |
| `RELEASE_SIGNING_PASSWORD` | The certificate password |

The step never echoes either value, writes the PFX only to the runner's temp
directory, and deletes it in a `finally` block. Signatures need a code-signing
certificate from a public CA (the OS vendor trust store does not accept
self-signed certificates for SmartScreen purposes).

## Dependency advisory review

Executed for this release (2026-12-16), direct runtime dependencies only
(`requirements.lock` is deliberately tiny):

```
GET https://pypi.org/pypi/cryptography/51.0.1/json  → "vulnerabilities": []
GET https://pypi.org/pypi/jsonschema/4.26.0/json     → "vulnerabilities": []
```

Both pinned dependencies: **0 known vulnerabilities** (PyPI mirrors the OSV /
GitHub Advisory data). Re-run before every release:

```bash
python3 - <<'EOF'
import json, urllib.request
for raw in open("requirements.lock"):
    line = raw.split("#", 1)[0].strip()          # drop comments
    if "==" not in line: continue
    name, _, ver = line.partition("==")
    ver = ver.split(";", 1)[0].strip()            # drop platform markers
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{ver}/json") as r:
        vulns = json.load(r).get("vulnerabilities") or []
    print(f"{name}=={ver}: {len(vulns)} known vulnerabilities")
EOF
```

Any non-zero count blocks the release until the pin is bumped or the advisory is
triaged. Repository-wide: enable **Dependabot alerts** in *Settings → Code
security* (it was disabled on 2026-12-16; the API token cannot enable it) so new
advisories also arrive by email.

## SLOs (how each one is measured)

| SLO | Target | Measurement |
| --- | --- | --- |
| Merge safety | 100% of merges have green required checks | Actions run history per PR |
| Shipped artifact installs | 100% of `windows-installer` runs pass silent install + uninstall | The `Verify MSI…` step on every main build |
| High/critical vuln in a pinned dependency | Patched release within 7 days of advisory | The advisory-review command above, run per release |
| Child-process leaks | 0 orphaned sidecar processes after app close | Kill-on-close Job Object (`sidecar/job.rs`, native Rust tests) |
| Approval replay/expiry abuse | 0 successful replays | Adversarial tests: expiry+replay DENY, `E_APPROVAL_MISMATCH` |

## Rollback procedure

**For a user (previous version back):** the updater records `previous`/`staged`
before every apply; on a refused or failed apply it rolls back to the previous
MSI automatically (`installer/updater.py`, `UpgradeRefused` keeps the rollback
point intact — covered by tests). Manual path: uninstall from *Apps*, install the
previous release's MSI from its Actions run artifact.

**For a maintainer (yank a bad release):** mark the release notes as withdrawn,
publish a follow-up release from the last good commit, and — if the issue is a
vulnerability — publish a GitHub Security Advisory first (below), then the fix.

## Publishing a security advisory

1. *Security → Advisories → New draft security advisory* (or
   `gh api repos/OWNER/REPO/security-advisories -f ...`).
2. Fill: affected package + versions (from `requirements.lock`), severity (CVSS),
   description, and the patched version.
3. **Private** by default — coordinate the fix release while it stays draft.
4. Publish the advisory together with (or immediately before) the fixed MSI, then
   attach CVE if GitHub requests one.
5. Rollback guidance from the section above goes into the advisory text.
