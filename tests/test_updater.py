"""P7 — a signed update or no update. F-09: a bad signature means the install is refused.

The private key here is generated inside the test and thrown away; nothing in the repository
signs anything. What is proven is the verifier: every way an offer can be wrong ends in
`E_UPGRADE_REFUSED`, and the previous version is left untouched.
"""
from __future__ import annotations

import base64
import hashlib
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import pytest
from installer.updater import (KeyRing, Offer, UpdateState, Updater, UpgradeRefused,
                               is_newer, parse_version, sign_offer, verify_signature)


def keypair():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    priv = Ed25519PrivateKey.generate()
    raw = priv.private_bytes(encoding=serialization.Encoding.Raw,
                             format=serialization.PrivateFormat.Raw,
                             encryption_algorithm=serialization.NoEncryption())
    pub = priv.public_key().public_bytes(encoding=serialization.Encoding.Raw,
                                         format=serialization.PublicFormat.Raw)
    return raw, base64.b64encode(pub).decode()


def make(tmp_path, *, version="1.2.0", content=b"installer-bytes", key_id="k1", channel="stable"):
    priv, pub = keypair()
    ring = KeyRing(keys={key_id: pub})
    pkg = tmp_path / f"AURA_{version}_x64.msi"
    pkg.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    offer = {"version": version, "sha256": digest,
             "signature": sign_offer(version, digest, priv, key_id, "https://aura.local/notes"),
             "notes_url": "https://aura.local/notes"}
    st = UpdateState(current="1.1.0", channel=channel)
    sp = tmp_path / "update_state.json"
    st.save(sp)
    applied: list[str] = []
    up = Updater(keyring=ring, state_path=sp, channel=channel,
                 apply_fn=lambda o, p: applied.append(o.version))
    return up, offer, pkg, applied, priv, ring


# ── semver ───────────────────────────────────────────────────────────────────
def test_version_order_and_prerelease_rules():
    assert is_newer("1.2.0", "1.1.9") and not is_newer("1.1.9", "1.2.0")
    assert is_newer("1.2.0", "1.2.0-beta")          # a release beats its pre-release
    assert not is_newer("1.2.0-beta", "1.2.0")
    assert not is_newer("1.2.0", "1.2.0")            # same version is not an update
    with pytest.raises(UpgradeRefused):
        parse_version("1.2")


# ── the offer ────────────────────────────────────────────────────────────────
def test_a_good_offer_verifies_and_reports_newer(tmp_path):
    up, offer, pkg, applied, priv, ring = make(tmp_path)
    out = up.check(offer)
    assert out["newer"] is True and out["key_id"] == "k1"
    assert out["installable"] is True
    assert applied == [], "check() must never install anything"


def test_an_offer_signed_by_a_key_not_in_the_ring_is_refused(tmp_path):
    up, offer, *_ = make(tmp_path)
    up.keyring = KeyRing(keys={"other": "A" * 43 + "="})
    with pytest.raises(UpgradeRefused) as e:
        up.check(offer)
    assert e.value.code == "E_UPGRADE_REFUSED"
    assert "not in the trusted ring" in e.value.reason


def test_mutating_the_version_breaks_the_signature(tmp_path):
    up, offer, pkg, applied, priv, ring = make(tmp_path)
    tampered = dict(offer, version="1.3.0")
    with pytest.raises(UpgradeRefused) as e:
        up.check(tampered)
    assert "signature does not match" in e.value.reason


def test_mutating_the_hash_breaks_the_signature(tmp_path):
    up, offer, pkg, applied, priv, ring = make(tmp_path)
    tampered = dict(offer, sha256="0" * 64)
    with pytest.raises(UpgradeRefused):
        up.check(tampered)


def test_mutating_notes_url_breaks_the_signature(tmp_path):
    up, offer, pkg, applied, priv, ring = make(tmp_path)
    tampered = dict(offer, notes_url="https://evil.example/notes")
    with pytest.raises(UpgradeRefused):
        up.check(tampered)


def test_a_signature_in_the_wrong_shape_is_refused(tmp_path):
    up, offer, *_ = make(tmp_path)
    for bad in ["not-a-signature", "rsa:k1:abc", f"ed25519:k1:{'!' * 20}"]:
        with pytest.raises(UpgradeRefused):
            up.check(dict(offer, signature=bad))


def test_an_empty_keyring_refuses_everything(tmp_path):
    up, offer, *_ = make(tmp_path)
    up.keyring = KeyRing()
    with pytest.raises(UpgradeRefused) as e:
        up.check(offer)
    assert "not in the trusted ring" in e.value.reason


# ── install-time checks ──────────────────────────────────────────────────────
def test_install_applies_the_package_and_records_the_rollback_point(tmp_path):
    up, offer, pkg, applied, *_ = make(tmp_path)
    out = up.install(offer, pkg)
    assert out == {"installed": "1.2.0", "previous": "1.1.0", "key_id": "k1"}
    assert applied == ["1.2.0"]
    st = UpdateState.load(up.state_path)
    assert st.current == "1.2.0" and st.previous == "1.1.0" and st.staged is None


def test_a_package_whose_bytes_do_not_match_the_signed_hash_is_refused(tmp_path):
    up, offer, pkg, applied, *_ = make(tmp_path)
    pkg.write_bytes(b"swapped-out-by-an-attacker")
    with pytest.raises(UpgradeRefused) as e:
        up.install(offer, pkg)
    assert "does not match the signed" in e.value.reason
    assert applied == [], "nothing may be applied"
    assert UpdateState.load(up.state_path).current == "1.1.0"


def test_a_downgrade_is_refused_even_when_correctly_signed(tmp_path):
    up, offer, pkg, applied, priv, ring = make(tmp_path, version="1.0.0")
    with pytest.raises(UpgradeRefused) as e:
        up.install(offer, pkg)
    assert "downgrade" in e.value.reason or "not newer" in e.value.reason
    assert applied == []


def test_a_beta_offer_is_refused_on_the_stable_channel(tmp_path):
    up, offer, *_ = make(tmp_path, version="2.0.0-beta", channel="stable")
    with pytest.raises(UpgradeRefused) as e:
        up.check(offer)
    assert "channel" in e.value.reason


def test_no_apply_backend_means_refusal_not_a_silent_no_op(tmp_path):
    up, offer, pkg, *_ = make(tmp_path)
    up.apply_fn = None
    with pytest.raises(UpgradeRefused) as e:
        up.install(offer, pkg)
    assert "cannot replace itself" in e.value.reason
    assert UpdateState.load(up.state_path).current == "1.1.0"


def test_a_missing_package_file_is_refused(tmp_path):
    up, offer, pkg, *_ = make(tmp_path)
    pkg.unlink()
    with pytest.raises(UpgradeRefused) as e:
        up.install(offer, pkg)
    assert "cannot read package" in e.value.reason


# ── rollback ─────────────────────────────────────────────────────────────────
def test_rollback_returns_to_the_previous_version(tmp_path):
    up, offer, pkg, applied, *_ = make(tmp_path)
    up.install(offer, pkg)
    out = up.rollback()
    assert out == {"rolled_back_to": "1.1.0", "was": "1.2.0"}
    assert applied == ["1.2.0", "1.1.0"]


def test_rollback_with_no_history_is_refused(tmp_path):
    up, *_ = make(tmp_path)
    with pytest.raises(UpgradeRefused) as e:
        up.rollback()
    assert "nothing to roll back" in e.value.reason


# ── state file integrity ─────────────────────────────────────────────────────
def test_an_unreadable_state_file_refuses_rather_than_resetting(tmp_path):
    up, *_ = make(tmp_path)
    up.state_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(UpgradeRefused) as e:
        up.state()
    assert "unreadable" in e.value.reason


def test_the_state_file_is_written_atomically(tmp_path):
    up, *_ = make(tmp_path)
    st = UpdateState(current="1.0.0"); st.save(up.state_path)
    assert not list(tmp_path.glob("*.tmp")), "a crash must not leave a half-written state"
    assert json.loads(up.state_path.read_text())["current"] == "1.0.0"


# ── the IPC path: an offer arrives over the bridge ───────────────────────────
def test_update_offer_over_ipc_is_verified_and_never_installed(tmp_path, monkeypatch):
    """The contract's 8th op. An offer that arrives over IPC gets a signature check and a
    version comparison — not an install. E_UPGRADE_REFUSED for anything unsigned."""
    import asyncio
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))
    from myagent.api.ipc import Bridge, new_envelope
    from myagent.policy.policy import PolicyEngine
    from myagent.providers.router import Router
    from myagent.runtime import Runtime
    from myagent.storage.db import Store, Vault
    from myagent.tools.executor import Executor

    up, offer, pkg, applied, priv, ring = make(tmp_path)
    home = tmp_path / "home"; home.mkdir()
    ring.save(home / "keys.json")
    UpdateState(current="1.1.0").save(home / "update_state.json")
    monkeypatch.setenv("AURA_HOME", str(home))

    eng = PolicyEngine(allow_roots=(tmp_path,))
    rt = Runtime(router=Router([]), store=Store(tmp_path / "a.db", vault=Vault(b"k" * 32)),
                 engine=eng, executor=Executor(engine=eng, trash_dir=tmp_path / "trash"))
    bridge = rt.wire(Bridge())

    async def flow():
        ok = await bridge.call(new_envelope("UpdateOffer", offer, bridge.token.value))
        assert ok["ok"] is True and ok["result"]["newer"] is True
        assert ok["result"]["installable"] is False, "the runtime never installs"

        bad = dict(offer, version="9.9.9")
        refused = await bridge.call(new_envelope("UpdateOffer", bad, bridge.token.value))
        assert refused["ok"] is False
        assert refused["error"]["code"] == "E_UPGRADE_REFUSED"
        assert refused["error"]["retryable"] is False

    asyncio.run(flow())
    assert applied == []


def test_every_handle_confirm_survives_an_update_refusal_code(tmp_path):
    """`E_UPGRADE_REFUSED` is a real code in the runtime's enum, not only a string in the installer."""
    from myagent.errors import Code, UpgradeRefused as RuntimeRefused
    assert Code.E_UPGRADE_REFUSED.value == "E_UPGRADE_REFUSED"
    assert RuntimeRefused("x").code is Code.E_UPGRADE_REFUSED
    assert RuntimeRefused("x").to_dict()["retryable"] is False


# ── SBOM and the audit's own guard ───────────────────────────────────────────
def test_sbom_lists_every_third_party_import_and_is_regenerable():
    """SBOM.json must match what a fresh generator produces, or it is a stale claim."""
    import subprocess
    root = pathlib.Path(__file__).resolve().parents[1]
    fresh = subprocess.run([sys.executable, str(root / "scripts/gen_sbom.py")],
                           capture_output=True, text=True, timeout=60)
    assert fresh.returncode == 0
    doc = json.loads(fresh.stdout)
    names = {c["name"] for c in doc["components"] if c["group"] == "python"}
    assert {"cryptography", "jsonschema"} <= names
    npm = {c["name"] for c in doc["components"] if c["group"] == "npm"}
    assert {"react", "react-dom"} <= npm
    assert all("\\" not in prop["value"] for component in doc["components"]
               if component["group"] == "python" for prop in component.get("properties", []))
    on_disk = json.loads((root / "SBOM.json").read_text(encoding="utf-8"))
    on_disk["metadata"]["timestamp"] = "x"          # the timestamp is the only thing that varies
    doc["metadata"]["timestamp"] = "x"
    assert on_disk == doc, "SBOM.json is stale — run: python3 scripts/gen_sbom.py > SBOM.json"
