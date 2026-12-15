#!/usr/bin/env python3
"""Release-side tooling for signed updates. The app never runs this; an operator does.

    python3 scripts/sign_update.py keygen --out ~/.aura/release.key --key-id aura-2026
    python3 scripts/sign_update.py sign --key ~/.aura/release.key --key-id aura-2026 \\
        --version 1.1.0 --package dist/AURA_1.1.0_x64.msi --notes-url https://aura.local/notes
    python3 scripts/sign_update.py verify --keyring installer/keys.json --offer offer.json

`sign` prints the offer JSON on stdout: that object is what goes into the update feed and
what the UI receives as an `UpdateOffer` IPC payload. It never prints the private key.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from installer.updater import KeyRing, Offer, UpgradeRefused, sign_offer, verify_signature  # noqa: E402


def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_keygen(a) -> int:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    priv = Ed25519PrivateKey.generate()
    raw = priv.private_bytes(encoding=serialization.Encoding.Raw,
                             format=serialization.PrivateFormat.Raw,
                             encryption_algorithm=serialization.NoEncryption())
    pub = priv.public_key().public_bytes(encoding=serialization.Encoding.Raw,
                                         format=serialization.PublicFormat.Raw)
    out = pathlib.Path(a.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(raw)
    os.chmod(out, 0o600)
    ring = KeyRing.load(pathlib.Path(a.keyring))
    ring.keys[a.key_id] = base64.b64encode(pub).decode()
    ring.save(pathlib.Path(a.keyring))
    print(f"private key written to {out} (0600, keep it off the repo)")
    print(f"public key {a.key_id} added to {a.keyring}")
    return 0


def cmd_sign(a) -> int:
    key = pathlib.Path(a.key).expanduser().read_bytes()
    if len(key) != 32:
        print("private key must be 32 raw bytes", file=sys.stderr)
        return 2
    digest = sha256_file(pathlib.Path(a.package))
    sig = sign_offer(a.version, digest, key, a.key_id, a.notes_url or "")
    offer = {"version": a.version, "sha256": digest, "signature": sig}
    if a.notes_url:
        offer["notes_url"] = a.notes_url
    print(json.dumps(offer, ensure_ascii=False, indent=1))
    return 0


def cmd_verify(a) -> int:
    ring = KeyRing.load(pathlib.Path(a.keyring))
    raw = json.loads(pathlib.Path(a.offer).read_text(encoding="utf-8"))
    try:
        key_id = verify_signature(Offer.parse(raw), ring)
    except UpgradeRefused as exc:
        print(f"REFUSED: {exc.reason}  ({exc.code})")
        return 1
    print(f"OK: signed by {key_id}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    k = sub.add_parser("keygen"); k.add_argument("--out", required=True)
    k.add_argument("--key-id", required=True); k.add_argument("--keyring", default=str(ROOT / "installer/keys.json"))
    k.set_defaults(fn=cmd_keygen)

    s = sub.add_parser("sign"); s.add_argument("--key", required=True); s.add_argument("--key-id", required=True)
    s.add_argument("--version", required=True); s.add_argument("--package", required=True)
    s.add_argument("--notes-url", default="")
    s.set_defaults(fn=cmd_sign)

    v = sub.add_parser("verify"); v.add_argument("--offer", required=True)
    v.add_argument("--keyring", default=str(ROOT / "installer/keys.json"))
    v.set_defaults(fn=cmd_verify)

    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
