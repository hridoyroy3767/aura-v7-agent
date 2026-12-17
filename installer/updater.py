"""P7 — signed updates, or no update at all.

The contract's rule (F-09): a bad signature means the install is refused and the previous
version keeps running. `E_UPGRADE_REFUSED` is the only way this module says no, and it says it
for *every* failure — unknown key, bad signature, mutated hash, downgrade, unreadable state.
Nothing here catches an exception and carries on.

How an offer is bound to its package:

    signature    = "ed25519:<key_id>:<base64(64-byte sig)>"
    signed bytes = b"aura-update-v1\\n" + version + "\\n" + sha256 + "\\n" + (notes_url or "")

`sha256` is the digest of the installer file. The signature therefore covers the *identity* of
the payload (its hash) without the verifier needing the file first: verify the offer, then hash
the downloaded file and compare. A file that does not hash to the signed value is never applied.

Keys: the private key never lives in this repository. `scripts/sign_update.py keygen` writes it
where the operator says (0600); the public key ships in `installer/keys.json`. With no trusted
key configured, every offer is refused — fail-closed by construction.

The verifier does not import the runtime: the installer runs before AURA does, so it carries
its own one-line error type and the same `E_UPGRADE_REFUSED` code the UI already knows.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import re
import time
from dataclasses import dataclass, field
from typing import Callable

SIGN_PREFIX = "ed25519"
DOMAIN = b"aura-update-v1\n"
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.]+))?$")
CHANNELS = ("stable", "beta")


class UpgradeRefused(Exception):
    """The only refusal. Carries the contract code so the UI can say `E_UPGRADE_REFUSED`."""

    code = "E_UPGRADE_REFUSED"

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.reason, "retryable": False}


# ── semver, small and strict ────────────────────────────────────────────────
def parse_version(v: str) -> tuple[int, int, int, str]:
    m = VERSION_RE.match(v or "")
    if not m:
        raise UpgradeRefused(f"not a version: {v!r}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4) or ""


def is_newer(candidate: str, current: str) -> bool:
    """A pre-release is *older* than its release; anything else compares numerically."""
    c, cur = parse_version(candidate), parse_version(current)
    if c[:3] != cur[:3]:
        return c[:3] > cur[:3]
    if c[3] == cur[3]:
        return False
    if c[3] == "":            # 1.2.0 > 1.2.0-beta
        return True
    if cur[3] == "":          # 1.2.0-beta < 1.2.0
        return False
    return c[3] > cur[3]      # both pre-releases: lexical, documented and good enough


# ── what is on disk ─────────────────────────────────────────────────────────
@dataclass
class UpdateState:
    """The state the updater reasons about. A file, not a database: it must survive a crash
    mid-upgrade and be readable by a human when something went wrong."""
    current: str = "0.0.0"
    previous: str | None = None
    #: the package file that installed `current` / `previous` — rollback has to
    #: re-apply a real file, and an empty path is not one.
    current_package: str | None = None
    previous_package: str | None = None
    channel: str = "stable"
    last_check: float = 0.0
    staged: dict | None = None

    @classmethod
    def load(cls, path: pathlib.Path) -> "UpdateState":
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            # An unreadable state file is not "no state": installing over it could brick the
            # install, so this refuses rather than guessing.
            raise UpgradeRefused(f"update state is unreadable: {exc}") from exc
        return cls(current=str(raw.get("current", "0.0.0")),
                   previous=raw.get("previous"),
                   current_package=raw.get("current_package"),
                   previous_package=raw.get("previous_package"),
                   channel=str(raw.get("channel", "stable")),
                   last_check=float(raw.get("last_check", 0.0)),
                   staged=raw.get("staged"))

    def save(self, path: pathlib.Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.__dict__, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)                 # atomic: a crash leaves the old state intact


# ── the offer and its signature ─────────────────────────────────────────────
@dataclass
class Offer:
    version: str
    sha256: str
    signature: str
    notes_url: str = ""

    @classmethod
    def parse(cls, raw: dict) -> "Offer":
        if not isinstance(raw, dict):
            raise UpgradeRefused("offer is not an object")
        missing = [k for k in ("version", "sha256", "signature") if not raw.get(k)]
        if missing:
            raise UpgradeRefused(f"offer missing {missing}")
        return cls(version=str(raw["version"]), sha256=str(raw["sha256"]),
                   signature=str(raw["signature"]), notes_url=str(raw.get("notes_url") or ""))

    def payload(self) -> bytes:
        return DOMAIN + self.version.encode() + b"\n" + self.sha256.encode() + b"\n" \
               + self.notes_url.encode()


@dataclass
class KeyRing:
    """Trusted public keys, keyed by id. Loaded from a file the operator controls."""
    keys: dict[str, str] = field(default_factory=dict)      # key_id → 32-byte pubkey (base64)

    @classmethod
    def load(cls, path: pathlib.Path) -> "KeyRing":
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise UpgradeRefused(f"key ring is unreadable: {exc}") from exc
        keys = raw.get("keys", raw) if isinstance(raw, dict) else {}
        return cls(keys={str(k): str(v) for k, v in keys.items()})

    def save(self, path: pathlib.Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"keys": self.keys}, indent=1), encoding="utf-8")


def sign_offer(version: str, sha256: str, private_key: bytes, key_id: str,
               notes_url: str = "") -> str:
    """Mint a signature. Used by the release script and by tests; never by the app."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # type: ignore
    off = Offer(version=version, sha256=sha256, signature="", notes_url=notes_url)
    sig = Ed25519PrivateKey.from_private_bytes(private_key).sign(off.payload())
    return f"{SIGN_PREFIX}:{key_id}:{base64.b64encode(sig).decode()}"


def verify_signature(offer: Offer, keyring: KeyRing) -> str:
    """Return the key id that signed this offer, or raise. Ed25519 only."""
    parts = offer.signature.split(":")
    if len(parts) != 3 or parts[0] != SIGN_PREFIX:
        raise UpgradeRefused("signature is not in the ed25519:<key_id>:<base64> form")
    _, key_id, b64 = parts
    pub_b64 = keyring.keys.get(key_id)
    if not pub_b64:
        raise UpgradeRefused(f"key id {key_id!r} is not in the trusted ring")
    try:
        pub = base64.b64decode(pub_b64)
        sig = base64.b64decode(b64)
    except Exception as exc:
        raise UpgradeRefused(f"signature is not valid base64: {exc}") from exc
    if len(pub) != 32 or len(sig) != 64:
        raise UpgradeRefused("wrong key or signature length for ed25519")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey  # type: ignore
    from cryptography.exceptions import InvalidSignature  # type: ignore
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(sig, offer.payload())
    except InvalidSignature as exc:
        raise UpgradeRefused("signature does not match this offer") from exc
    return key_id


# ── checking and installing ─────────────────────────────────────────────────
@dataclass
class Updater:
    keyring: KeyRing
    state_path: pathlib.Path
    channel: str = "stable"
    #: how the app is actually replaced. Injected so tests do not touch an install.
    apply_fn: Callable[[Offer, pathlib.Path], None] | None = None
    min_interval_s: float = 6 * 3600

    def state(self) -> UpdateState:
        st = UpdateState.load(self.state_path)
        return st

    def check(self, raw_offer: dict, *, now: float | None = None) -> dict:
        """The `UpdateOffer` IPC handler: verify, compare, and answer — never install."""
        st = self.state()
        offer = Offer.parse(raw_offer)
        key_id = verify_signature(offer, self.keyring)
        if not SHA_RE.match(offer.sha256):
            raise UpgradeRefused("sha256 is not 64 lowercase hex characters")
        if offer.version.endswith(tuple(f"-{c}" for c in CHANNELS)) and \
           offer.version.rsplit("-", 1)[-1] not in (self.channel,):
            raise UpgradeRefused(
                f"offer is for channel {offer.version.rsplit('-', 1)[-1]!r}, this install is {self.channel!r}")
        newer = is_newer(offer.version, st.current)
        return {"version": offer.version, "current": st.current, "newer": newer,
                "key_id": key_id, "sha256": offer.sha256,
                "installable": newer and bool(self.apply_fn is not None)}

    def install(self, raw_offer: dict, package: pathlib.Path) -> dict:
        """Apply a staged package. The hash is checked *again* here, against the real file."""
        st = self.state()
        offer = Offer.parse(raw_offer)
        key_id = verify_signature(offer, self.keyring)
        if not is_newer(offer.version, st.current):
            raise UpgradeRefused(
                f"{offer.version} is not newer than {st.current} — a downgrade is never an update")
        actual = _sha256_file(package)
        if actual != offer.sha256:
            raise UpgradeRefused(f"package sha256 {actual} does not match the signed {offer.sha256}")
        if self.apply_fn is None:
            raise UpgradeRefused("no apply backend — this build cannot replace itself")
        # Record the rollback point *before* touching anything: if apply dies mid-way the
        # next start knows what to go back to — including the exact package file that
        # installed the version being protected.
        st.previous, st.previous_package = st.current, st.current_package
        st.staged = {"version": offer.version, "sha256": offer.sha256}
        st.save(self.state_path)
        self.apply_fn(offer, package)
        st.current, st.current_package = offer.version, str(package)
        st.staged = None
        st.save(self.state_path)
        return {"installed": offer.version, "previous": st.previous, "key_id": key_id}

    def rollback(self) -> dict:
        """Return to the previous version. The MSI from before the last install is kept."""
        st = self.state()
        if not st.previous:
            raise UpgradeRefused("no previous version recorded — nothing to roll back to")
        if not st.previous_package:
            # Without the kept file there is nothing real to re-apply; an empty path
            # would only produce a confusing msiexec error later.
            raise UpgradeRefused("no previous package kept — nothing to roll back to")
        if self.apply_fn is None:
            raise UpgradeRefused("no apply backend — cannot roll back from this build")
        self.apply_fn(Offer(version=st.previous, sha256="", signature=""),
                      pathlib.Path(st.previous_package))
        st.current, st.previous = st.previous, st.current
        st.current_package, st.previous_package = st.previous_package, st.current_package
        st.save(self.state_path)
        return {"rolled_back_to": st.current, "was": st.previous}


# ── the Windows apply backend ──────────────────────────────────────────────
def msiexec_command(package: pathlib.Path, *, log: pathlib.Path | None = None) -> list[str]:
    """The exact argv Windows Installer gets.

    `/qn` = no UI, `/norestart` = never reboot the user's machine on its own;
    a reboot-required result is reported, not obeyed. The log is verbose (`/l*v`)
    because a silent install that went wrong must still leave evidence.
    """
    cmd = ["msiexec", "/i", str(package), "/qn", "/norestart"]
    if log is not None:
        cmd += ["/l*v", str(log)]
    return cmd


def _run_msiexec(argv: list[str]) -> int:
    import subprocess  # noqa: PLC0415 — deliberately local: the verifier runs pre-install
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=600, check=False)
    except OSError as exc:
        raise UpgradeRefused(f"msiexec could not run: {exc}") from exc
    return int(proc.returncode)


def msiexec_apply(offer: Offer, package: pathlib.Path, *,
                  run: Callable[[list[str]], int] | None = None,
                  log: pathlib.Path | None = None) -> None:
    """Replace the install with `package` through Windows Installer.

    The hash check already happened in `Updater.install` before this is called, and the
    rollback point is already on disk: a failed `msiexec` therefore leaves the state
    pointing at the previous version, and Windows Installer's own transaction undoes a
    half-applied copy. Any non-zero exit (1603 included) is a refusal — never a shrug.
    """
    if run is None and os.name != "nt":
        raise UpgradeRefused("msiexec apply exists only on Windows")
    if not str(package) or not pathlib.Path(package).is_file():
        raise UpgradeRefused(f"package is not a file: {package!s}")
    code = run(msiexec_command(pathlib.Path(package), log=log)) if run is not None \
        else _run_msiexec(msiexec_command(pathlib.Path(package), log=log))
    if code != 0:
        raise UpgradeRefused(
            f"msiexec exited {code} — install refused, rollback point kept, previous version intact")


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    except OSError as exc:
        raise UpgradeRefused(f"cannot read package: {exc}") from exc
    return h.hexdigest()
