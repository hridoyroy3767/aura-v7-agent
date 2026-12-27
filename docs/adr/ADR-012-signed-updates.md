# ADR-012 — an update is a signature check, not a download

**Status:** accepted (2026-12-13)

**Context.** P7 names "signed updates" and F-09 in the contract reads: bad signature → the install
is refused and the previous version keeps running, guard `E_UPGRADE_REFUSED`. The contract's 8th
IPC op, `UpdateOffer`, has existed in `ipc.schema.json` since P0 and had no handler.

**Decision.**

1. `installer/updater.py` is the whole verification path. Signatures are **Ed25519**, serialised
   as `ed25519:<key_id>:<base64>`, over a domain-separated canonical payload:

       b"aura-update-v1\n" + version + "\n" + sha256 + "\n" + notes_url

   The signed bytes cover the *hash of the installer*, so the offer can be verified before the
   package is downloaded; `install()` re-hashes the file it is about to apply and refuses a mismatch.
2. Every failure is `UpgradeRefused` → code `E_UPGRADE_REFUSED`, `retryable: false`. Unknown key
   id, malformed signature, mutated version/hash/notes_url, downgrade, channel mismatch, a missing
   package, an unreadable state file, no apply backend — all of them. There is no code path that
   logs and continues.
3. The public keys live in `installer/keys.json`; **no private key is in the repository**.
   `scripts/sign_update.py` is the operator tool (`keygen` writes the key 0600, `sign` prints the
   offer JSON, `verify` checks one). The app never signs and never holds a private key.
4. State is a JSON file written atomically, holding `current`, `previous` and `staged`. The
   rollback point is recorded **before** `apply` runs, so a crash mid-install still knows where
   to go back to.
5. `Runtime.wire` now handles `UpdateOffer`: it verifies and answers
   `{version, current, newer, key_id, installable}` — it **never installs**. Installing replaces
   the running binary; that is the host's job, after the UI shows the verdict.
6. The UI (`features/status/UpdateOffer.tsx`) displays the verdict. `E_UPGRADE_REFUSED` renders
   as a refusal with the reason; it is never softened into a generic error.

**Consequences.**
- What is proven here: 21 tests in `tests/test_updater.py`, including the IPC path and "mutation
  of any signed field breaks the signature".
- What is *not* proven: an actual MSI install, Authenticode, or the msiexec invocation on Windows.
  `apply_fn` is injected and defaults to `None`, which is itself a refusal ("this build cannot
  replace itself") rather than a fake success.
- Channel handling is deliberately simple: a `-beta` offer is refused on `stable`, and the check
  is by suffix. A real feed would carry the channel in the manifest; this is the honest small version.

**What would force a revisit.** A second signing scheme (minisign as the contract's node note
mentions) → `sign_offer`/`verify_signature` gain a second branch, or a keyring gains per-key
algorithm tags. Neither is needed to refuse a bad update today.
