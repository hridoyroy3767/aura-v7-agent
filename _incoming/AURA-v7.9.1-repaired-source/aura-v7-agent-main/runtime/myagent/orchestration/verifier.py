"""Verify the shape and strength of an action's evidence before claiming success.

An executor's `ok=True` is not itself proof. Each known verb must provide its minimal evidence
shape; missing or fabricated-looking payloads are `uncertain`, not success. This module does not
repeat the side effect or infer success from prose. Operations that only prepared an action (for
example `open_app`, where the host launch has not happened yet) remain explicitly uncertain.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SHA_PREFIX = re.compile(r"^[0-9a-f]{16}…$")
_SNAPSHOT = re.compile(r"^[0-9a-f]{16}$")


@dataclass(frozen=True)
class VerifiedResult:
    status: str                 # ok | uncertain | failed
    ok: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "ok": self.ok, "reason": self.reason}


# Evidence keys that distinguish an actual executor result from a bare success assertion.
_REQUIRED: dict[str, tuple[str, ...]] = {
    "read_file": ("path", "bytes", "sha256", "text"),
    "write_file": ("path", "sha256", "bytes", "created", "changed"),
    "trash": ("trash_id", "restorable_from", "original"),
    "click_element": ("clicked", "window"),
    "set_value": ("field", "window", "value_after", "characters", "snapshot"),
    "capture_window": ("bytes", "sha256", "dpi", "width", "height", "window_title", "trust"),
    "draft_message": ("draft_id", "channel", "target", "body_bytes", "sha256"),
    "send_message": ("message_id", "channel", "to", "sha256", "bytes"),
    "set_volume": ("level", "requested", "changed"),
    # Phase 3 — window + keyboard/mouse: each verb's proof that the OS actually did it
    "focus_window": ("window", "focused"),
    "close_window": ("window", "closed"),
    "move_window": ("window", "left", "top", "width", "height"),
    "type_keys": ("window", "keys", "sent", "characters"),
    "click_at": ("window", "x", "y", "clicked"),
    "scroll": ("window", "x", "y", "amount", "scrolled"),
    "read_page": ("url", "title", "chars", "truncated", "sha256", "trust", "text"),
    "fill_form": ("form_id", "selector", "fields", "values", "snapshot"),
    "submit_form": ("confirmation_id", "form_id", "fields", "snapshot"),
    # v7.1 — open_app really launches; this is the proof the launcher must hand back
    "open_app": ("exe_id", "path", "pid", "window_title", "launched"),
    "open_url": ("url", "shell_accepted"),
    "get_volume": ("level", "muted"),
    "set_mute": ("muted", "requested", "changed"),
    "get_system_status": ("battery_percent", "disk_free_bytes", "ram_percent",
                          "cpu_percent", "network_connected", "checked_at"),
    "open_windows_settings": ("section", "uri", "shell_accepted"),
    "set_wifi_state": ("radio", "requested", "state_after", "changed"),
    "set_bluetooth_state": ("radio", "requested", "state_after", "changed"),
    "search_web": ("query", "provider", "checked_at", "live", "results"),
    "get_latest_news": ("query", "provider", "checked_at", "live", "results"),
    "search_contact": ("name", "matches", "exact"),
}


def _nonempty_string(data: Mapping, key: str) -> bool:
    return isinstance(data.get(key), str) and bool(data[key].strip())


def _valid(result: Mapping, verb: str, data: Mapping) -> bool:
    required = _REQUIRED.get(verb)
    if required is None or any(k not in data for k in required):
        return False
    for k in ("path", "trash_id", "restorable_from", "original", "window", "field", "snapshot",
              "confirmation_id", "form_id", "selector", "url", "title", "window_title",
              "message_id", "channel", "target", "to", "draft_id"):
        if k in required and not _nonempty_string(data, k):
            return False
    for k in ("sha256",):
        if k in required and not isinstance(data.get(k), str):
            return False
    if "sha256" in data:
        valid_hash = bool(_SHA256.fullmatch(data["sha256"]) or _SHA_PREFIX.fullmatch(data["sha256"]))
        if not valid_hash:
            return False
    if "snapshot" in data and not _SNAPSHOT.fullmatch(str(data["snapshot"])):
        return False
    if "bytes" in data and (not isinstance(data["bytes"], int) or isinstance(data["bytes"], bool) or data["bytes"] < 0):
        return False
    if "body_bytes" in data and (not isinstance(data["body_bytes"], int) or data["body_bytes"] < 1):
        return False
    if "characters" in data and (not isinstance(data["characters"], int) or data["characters"] < 0):
        return False
    if "chars" in data and (not isinstance(data["chars"], int) or data["chars"] < 0):
        return False
    if "fields" in data and (not isinstance(data["fields"], list) or not all(isinstance(x, str) for x in data["fields"])):
        return False
    if verb == "click_element":
        clicked = data.get("clicked")
        return (isinstance(clicked, Mapping) and _nonempty_string(clicked, "name") and
                _nonempty_string(clicked, "snapshot"))
    if verb == "set_value":
        return len(data["value_after"]) == data["characters"]
    if verb in ("capture_window", "read_page"):
        return data.get("trust") == "untrusted"
    if verb == "fill_form":
        return isinstance(data["values"], Mapping) and set(data["fields"]) == set(data["values"])
    if verb == "focus_window":
        return data.get("focused") is True
    if verb == "close_window":
        return data.get("closed") is True
    if verb == "move_window":
        ints = all(isinstance(data.get(k), int) and not isinstance(data.get(k), bool)
                   for k in ("left", "top", "width", "height"))
        return ints and data["width"] >= 1 and data["height"] >= 1
    if verb == "type_keys":
        return (data.get("sent") is True and isinstance(data.get("keys"), str) and bool(data["keys"])
                and isinstance(data.get("characters"), int) and not isinstance(data.get("characters"), bool)
                and data["characters"] >= 1)
    if verb == "click_at":
        xy = all(isinstance(data.get(k), int) and not isinstance(data.get(k), bool)
                 and 0 <= data[k] <= 32767 for k in ("x", "y"))
        return data.get("clicked") is True and xy
    if verb == "scroll":
        xy = all(isinstance(data.get(k), int) and not isinstance(data.get(k), bool)
                 and 0 <= data[k] <= 32767 for k in ("x", "y"))
        amt = isinstance(data.get("amount"), int) and not isinstance(data.get("amount"), bool)
        return data.get("scrolled") is True and xy and amt and data["amount"] != 0
    if verb == "set_volume":
        return (isinstance(data["level"], int) and 0 <= data["level"] <= 100 and
                isinstance(data["requested"], int) and isinstance(data["changed"], bool))
    if verb == "write_file":
        return isinstance(data["created"], bool) and isinstance(data["changed"], bool)
    if verb == "read_file":
        return isinstance(data["text"], str)
    if verb == "read_page":
        return isinstance(data["truncated"], bool) and isinstance(data["text"], str)
    # v7.1 — light type checks on the new evidence shapes
    if verb == "get_volume":
        return (isinstance(data.get("level"), int) and 0 <= data["level"] <= 100
                and isinstance(data.get("muted"), bool))
    if verb == "set_mute":
        return isinstance(data.get("muted"), bool) and isinstance(data.get("changed"), bool)
    if verb in ("set_wifi_state", "set_bluetooth_state"):
        return (data.get("state_after") in ("on", "off")
                and isinstance(data.get("changed"), bool))
    if verb in ("search_web", "get_latest_news"):
        return isinstance(data.get("results"), list)
    if verb == "open_windows_settings":
        return data.get("uri", "").startswith("ms-settings:") and data.get("shell_accepted") is True
    if verb == "open_url":
        url = data.get("url")
        return (isinstance(url, str) and url.startswith(("http://", "https://"))
                and data.get("shell_accepted") is True)
    if verb == "get_system_status":
        return isinstance(data.get("checked_at"), (int, float))
    if verb == "search_contact":
        return (_nonempty_string(data, "name")
                and isinstance(data.get("matches"), list) and len(data["matches"]) >= 1
                and isinstance(data.get("exact"), bool))
    return True


class Verifier:
    """Classify executor output conservatively; only complete, known evidence is `ok`."""

    def verify(self, action_result: Any) -> VerifiedResult:
        if not isinstance(action_result, Mapping):
            return VerifiedResult("uncertain", False, "action result is not a mapping")
        if action_result.get("ok") is False:
            return VerifiedResult("failed", False, "executor reported failure")
        if action_result.get("ok") is not True:
            return VerifiedResult("uncertain", False, "missing explicit executor success")
        if action_result.get("verified") is not True:
            return VerifiedResult("uncertain", False, "executor did not mark evidence verified")
        verb = action_result.get("verb")
        data = action_result.get("data")
        ms = action_result.get("ms")
        if not isinstance(verb, str) or not isinstance(data, Mapping):
            return VerifiedResult("uncertain", False, "missing verb or evidence object")
        if not isinstance(ms, int) or isinstance(ms, bool) or ms < 0:
            return VerifiedResult("uncertain", False, "invalid action timing evidence")
        if verb == "open_app":
            # v7.1: the runtime launches and reports the OS's own pid + window.
            # Anything less stays uncertain — never "ok" on a resolved path alone.
            if data.get("launched") is not True:
                return VerifiedResult("uncertain", False, "launcher did not confirm a launch")
            pid = data.get("pid")
            if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
                return VerifiedResult("uncertain", False, "no live process id from the launcher")
            if not _nonempty_string(data, "window_title"):
                return VerifiedResult("uncertain", False,
                                      "launched, but no window has been observed yet")
        if not _valid(action_result, verb, data):
            return VerifiedResult("uncertain", False, "evidence is incomplete or has an invalid shape")
        return VerifiedResult("ok", True, "required evidence shape is present")
