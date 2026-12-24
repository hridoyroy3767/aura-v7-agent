"""P7 — version-rollback e2e against the real built MSIs and real msiexec.

Usage: python scripts/msi_rollback_e2e.py <old.msi> <new.msi> <old_ver> <new_ver>

Runs on the Windows CI runner only (it needs Windows Installer and the registry).
Every step below must hold or the script exits 1 with a `::error` annotation, so
the failure is visible in the run summary without digging through raw logs:

  1. install OLD            → exactly one AURA entry, DisplayVersion = old
  2. Updater.install → NEW  → version is new, exactly one entry (old ProductCode
                              removed by the real major upgrade)
  3. rollback() after that success
                            → refused by the MSI's own downgrade guard; the newer
                              version stays installed and the state is untouched
                              (a rollback can never silently downgrade)
  4. raw msiexec OLD over NEW
                            → non-zero exit (DowngradeErrorMessage), still new
  5. corrupt package, correctly signed
                            → UpgradeRefused, still new, rollback point on disk
  6. rollback()             → re-applies the kept NEW package with real msiexec,
                              state swapped, install healthy
  7. uninstall              → zero AURA entries

The signing key is generated here and thrown away: this never touches the
shipping keyring in installer/keys.json, and no secret exists in the repo.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from installer.updater import (KeyRing, UpdateState, Updater, UpgradeRefused,  # noqa: E402
                               msiexec_apply, sign_offer)

STEP = 0


def fail(msg: str) -> None:
    print(f"::error::version-rollback e2e failed: {msg}", flush=True)
    raise SystemExit(1)


def step(msg: str) -> None:
    global STEP
    STEP += 1
    print(f"[e2e {STEP}] {msg}", flush=True)


def expect(cond: bool, msg: str) -> None:
    if not cond:
        fail(msg)


def aura_entries() -> dict[str, str]:
    """product key → DisplayVersion for every installed AURA (both registry views)."""
    import winreg

    found: dict[str, str] = {}
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                  r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                                  0, winreg.KEY_READ | view)
        except OSError:
            continue
        with root:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(root, sub) as sk:
                        if winreg.QueryValueEx(sk, "DisplayName")[0] != "AURA":
                            continue
                        found[sub] = str(winreg.QueryValueEx(sk, "DisplayVersion")[0])
                except OSError:
                    continue
    return found


def msiexec(pkg: pathlib.Path, *, log: pathlib.Path, action: str = "/i") -> int:
    argv = ["msiexec", action, str(pkg), "/qn", "/norestart", "/l*v", str(log)]
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=600, check=False)
    return int(proc.returncode)


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def make_offer(version: str, package: pathlib.Path, priv: bytes, key_id: str) -> dict:
    digest = sha256_file(package)
    return {"version": version, "sha256": digest,
            "signature": sign_offer(version, digest, priv, key_id)}


def main() -> int:
    if os.name != "nt":
        fail("this e2e needs Windows Installer — run it on the Windows runner")
    if len(sys.argv) != 5:
        fail("usage: msi_rollback_e2e.py <old.msi> <new.msi> <old_ver> <new_ver>")

    old, new = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    old_ver, new_ver = sys.argv[3], sys.argv[4]
    expect(old.is_file() and new.is_file(), f"packages missing: {old} {new}")

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    work = pathlib.Path(tempfile.mkdtemp(prefix="aura-rollback-e2e-"))
    logs = work / "logs"
    logs.mkdir()
    priv_raw = Ed25519PrivateKey.generate().private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption())
    pub = base64.b64encode(Ed25519PrivateKey.from_private_bytes(priv_raw)
                           .public_key().public_bytes(
                               serialization.Encoding.Raw,
                               serialization.PublicFormat.Raw)).decode()
    ring = KeyRing(keys={"e2e": pub})

    # 1 — baseline install of the old build
    step(f"install OLD {old_ver}")
    rc = msiexec(old, log=logs / "01-old-install.log")
    expect(rc in (0, 3010), f"OLD install exited {rc}")
    entries = aura_entries()
    expect(list(entries.values()) == [old_ver],
           f"after OLD install expected [{old_ver}], got {entries}")

    # 2 — real Updater upgrade OLD → NEW (signature verified, real msiexec)
    step(f"Updater.install upgrade {old_ver} → {new_ver}")
    state_path = work / "update_state.json"
    UpdateState(current=old_ver, current_package=str(old)).save(state_path)
    up = Updater(keyring=ring, state_path=state_path, apply_fn=msiexec_apply)
    try:
        out = up.install(make_offer(new_ver, new, priv_raw, "e2e"), new)
    except UpgradeRefused as e:
        fail(f"upgrade refused: {e.reason}")
    expect(out["installed"] == new_ver, f"install answered {out}")
    entries = aura_entries()
    expect(list(entries.values()) == [new_ver],
           f"after upgrade expected exactly [{new_ver}], got {entries}")
    st = UpdateState.load(state_path)
    expect(st.current == new_ver and st.previous == old_ver, f"state after upgrade: {st.__dict__}")
    expect(st.previous_package == str(old), "the OLD package must be kept as the rollback file")

    # 3 — rollback right after a *successful* upgrade: the MSI's own downgrade
    # guard must refuse it; nothing may change silently. (Requires
    # bundle.windows.allowDowngrades=false — without it the template emits
    # AllowDowngrades=yes and an old MSI would silently replace a newer one.)
    step("rollback() after success is refused by the downgrade guard")
    rolled = None
    try:
        rolled = up.rollback()
    except UpgradeRefused as e:
        expect("msiexec exited" in e.reason, f"unexpected refusal: {e.reason}")
    if rolled is not None:
        fail(f"rollback silently downgraded (returned {rolled}); entries={aura_entries()} "
             f"previous_package={UpdateState.load(state_path).previous_package} "
             f"— is bundle.windows.allowDowngrades=false in tauri.conf?")
    entries = aura_entries()
    expect(list(entries.values()) == [new_ver],
           f"refused rollback must leave {new_ver} installed, got {entries}")
    st = UpdateState.load(state_path)
    expect(st.current == new_ver and st.previous == old_ver,
           f"refused rollback must not touch state, got {st.__dict__}")

    # 4 — the same guard via raw msiexec (the pure Windows Installer property),
    # including the template's own refusal message in the verbose log.
    step("raw msiexec OLD over NEW is refused")
    down_log = logs / "04-downgrade.log"
    rc = msiexec(old, log=down_log)
    expect(rc != 0, "installing the old MSI over the newer one must exit non-zero")
    # msiexec verbose logs are UTF-16LE (NUL between ASCII bytes); decode both
    # ways and strip NULs so the template's message is findable either way.
    raw_log = down_log.read_bytes() if down_log.exists() else b""
    if raw_log.startswith((b"\xff\xfe", b"\xfe\xff")):
        log_text = raw_log.decode("utf-16", errors="replace")
    else:
        log_text = raw_log.decode("utf-8", errors="replace")
    log_flat = log_text.replace("\x00", "")
    if "A newer version of AURA is already installed." not in log_flat:
        fail(f"downgrade rc={rc}, log_exists={down_log.exists()} bytes={len(raw_log)} "
             f"head={log_flat[:180]!r}")
    entries = aura_entries()
    expect(list(entries.values()) == [new_ver], f"still expected {new_ver}, got {entries}")

    # 5 — a corrupt package whose hash matches its signed offer
    step("corrupt package is refused, rollback point kept")
    corrupt = work / "corrupt.msi"
    corrupt.write_bytes(new.read_bytes()[:2048] + os.urandom(64))
    # a version that is strictly NEWER than the just-installed build (the old
    # literal "9.9.9" only worked while the product version was < 10; the
    # updater refuses it as a downgrade once the real version passes 9.x).
    _cv = [int(x) for x in new_ver.split(".")]
    corrupt_ver = f"{_cv[0]}.{_cv[1]}.{_cv[2] + 1}"
    try:
        up.install(make_offer(corrupt_ver, corrupt, priv_raw, "e2e"), corrupt)
        fail("a corrupt package was applied — install must refuse it")
    except UpgradeRefused as e:
        expect("msiexec exited" in e.reason, f"unexpected refusal: {e.reason}")
    entries = aura_entries()
    expect(list(entries.values()) == [new_ver], f"failed upgrade must keep {new_ver}, got {entries}")
    st = UpdateState.load(state_path)
    expect(st.current == new_ver and st.staged is not None,
           f"rollback point must survive the failure, got {st.__dict__}")

    # 6 — rollback re-applies the kept NEW package with real msiexec
    step("rollback() re-applies the kept package")
    try:
        out = up.rollback()
    except UpgradeRefused as e:
        fail(f"rollback refused: {e.reason}")
    expect(out == {"rolled_back_to": new_ver, "was": new_ver}, f"rollback answered {out}")
    entries = aura_entries()
    expect(list(entries.values()) == [new_ver],
           f"after rollback expected [{new_ver}], got {entries}")
    st = UpdateState.load(state_path)
    expect(st.current == new_ver and st.staged is not None,
           f"state after rollback: {st.__dict__}")

    # 7 — clean uninstall
    step("uninstall leaves nothing behind")
    rc = msiexec(new, log=logs / "07-uninstall.log", action="/x")
    expect(rc in (0, 3010), f"uninstall exited {rc}")
    entries = aura_entries()
    expect(entries == {}, f"uninstall must leave zero AURA entries, got {entries}")

    print("[e2e] all 7 steps passed", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 — any surprise is a failed e2e
        fail(f"{type(exc).__name__}: {exc}")
