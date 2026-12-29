"""Verify the shape and strength of an action's evidence before claiming success.

An executor's `ok=True` is not itself proof. Each known verb must provide its minimal evidence
shape; missing or fabricated-looking payloads are `uncertain`, not success. This module does not
repeat the side effect or infer success from prose. Operations that only prepared an action (for
example `open_app`, where the host launch has not happened yet) remain explicitly uncertain.
"""
from __future__ import annotations

import math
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
    # v9.9 — brightness evidence: the level the OS reports AFTER the write.
    "set_brightness": ("level", "previous", "changed"),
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
    # v13.26.31 — CDP Phase B: launched is True only after the loopback
    # endpoint answered a probe (already_attached = it already was answering);
    # a launch that never answers raises in the handler instead of faking.
    "open_cdp_chrome": ("launched", "already_attached", "port", "profile_dir"),
    # v13.26.31 — MCP resources via manager (mode list|read).
    "mcp_resource": ("server", "mode"),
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
    # v8.1 — verbs that executed fine but were reported "failed" because the table
    # had no shape for them. Every verb in the contract's x-verbs (except run_shell,
    # which the gate denies before any evidence can exist) must have a shape here.
    "remember_memory": ("memory_id", "text", "kind", "saved"),
    "forget_memory": ("forgotten", "memory_id", "text"),
    "recall_memory": ("query", "count", "rows"),
    "adjust_volume": ("level", "previous", "requested_delta", "applied_delta"),
    "play_youtube": ("url", "query", "found_video", "shell_accepted", "playing_confirmed"),
    "list_browser_tabs": ("windows", "count"),
    "get_weather": ("location", "country", "temp_c", "feels_like_c", "desc"),
    "media_control": ("action", "sent"),
    # v13.25.13: the v13.17 handler sends Ctrl+W and reports keys/counts —
    # the old ("closed","tab_id") shape never matched, so every tab close
    # verified "uncertain" however it went.
    "close_browser_tab": ("window", "tab", "keys_sent"),
    "switch_browser_tab": ("window", "direction", "keys", "switched"),
    "system_doctor": ("ok", "problems", "checks", "summary"),
    "connect_wifi": ("ssid", "connected", "connected_ssid", "source"),
    "list_wifi_networks": ("networks", "count", "source"),
    "take_screenshot": ("path", "width", "height", "bytes"),
    "record_screen": ("path", "frames", "seconds", "mime"),
    "explain_screenshot": ("description", "path", "label"),
    # v13.0 — a vision click/type must carry where it acted and what it found.
    "screen_click": ("clicked", "target", "x", "y", "label"),
    # v13.26.26 — the double-click carries the same evidence plus `double`.
    "double_click": ("clicked", "double", "target", "x", "y", "label"),
    "new_browser_tab": ("window", "keys_sent", "opened"),
    "screen_type": ("typed", "chars", "clicked_first"),
    # v13.12 — the Computer Use Engine (capture → verify).
    "capture_screen": ("captured", "path", "width", "height", "bytes"),
    "analyze_screen": ("window", "text", "elements", "ocr_checked", "uia_checked"),
    "find_ui_element": ("found", "name", "window"),
    "click_ui_element": ("clicked", "method", "name"),
    "verify_action": ("checked", "verified", "reason"),
    # v13.25.10 — the now-confirming file verbs + their siblings carried no
    # shape, so an approved move/copy/rename/zip (or edit_spreadsheet /
    # write_document / unzip) executed successfully yet the task reported
    # FAILED ("evidence shape") — worse than no approval at all. Shapes
    # mirror the executor's actual evidence dicts; folder moves/renames
    # report bytes=None and stay honestly "uncertain", never fake-ok.
    "move_file": ("from", "to", "bytes"),
    "copy_file": ("from", "to", "bytes", "sha256"),
    "rename_file": ("from", "to", "bytes"),
    "zip_folder": ("archive", "bytes", "files"),
    "unzip_archive": ("archive", "to", "files"),
    "write_document": ("path", "created", "verified", "title", "paragraphs", "via"),
    "edit_spreadsheet": ("path", "created_file", "sheet", "cells_set",
                         "cells_verified", "formulas_unverified", "verified", "via"),
    "empty_recycle_bin": ("emptied", "hresult", "note"),
    "shutdown_pc": ("in_minutes", "seconds", "accepted", "note"),
    "cancel_shutdown": ("cancelled", "accepted"),
    # v13.25.12 audit — the last 19 verbs finally carry shapes, so a
    # successful run reports "ok" instead of a bogus evidence-shape failure.
    # Full TOOLS coverage is pinned by test (set(TOOLS) ⊆ _REQUIRED); every
    # shape mirrors its executor handler's actual evidence dict.
    "browser_key": ("window", "action", "keys_sent"),
    "calculate": ("expression", "result"),
    "forget_recipe": ("forgotten", "app", "goal"),
    "get_clipboard": ("text", "characters"),
    "list_app_recipes": ("count", "recipes"),
    "list_windows": ("count", "windows"),
    "lock_pc": ("locked",),
    "office_insert_text": ("document", "inserted_chars", "expected_chars", "via"),
    "office_set_cell": ("workbook", "sheet", "address", "value_set", "via"),
    "office_status": ("word", "excel", "via"),
    "open_folder": ("folder", "opened", "path", "pid"),
    "play_media": ("path", "opened", "from_folder", "note"),
    "read_document": ("path", "format", "characters", "text", "truncated"),
    "read_image_file": ("path", "description", "label"),
    "search_browser": ("url", "shell_accepted"),
    "search_files": ("query", "count", "matches", "truncated"),
    "set_clipboard": ("characters",),
    "set_reminder": ("id", "text", "due_at", "pending"),
    "set_window_state": ("window", "state_before", "state_after", "applied"),
}


def _nonempty_string(data: Mapping, key: str) -> bool:
    return isinstance(data.get(key), str) and bool(data[key].strip())


def _valid(result: Mapping, verb: str, data: Mapping) -> bool:
    if verb.startswith("mcp__"):
        # MCP Phase 1: dynamic tools have no static shape; the manager's
        # handler always returns server + tool + result (result may be any
        # bounded payload, including an honest empty text).
        return (_nonempty_string(data, "server") and _nonempty_string(data, "tool")
                and "result" in data)
    required = _REQUIRED.get(verb)
    if required is None or any(k not in data for k in required):
        return False
    for k in ("path", "trash_id", "restorable_from", "original", "window", "field", "snapshot",
              "confirmation_id", "form_id", "selector", "url", "title", "window_title",
              "message_id", "channel", "target", "to", "draft_id", "label", "from", "archive"):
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
    if verb == "set_brightness":
        return (isinstance(data.get("level"), int) and 0 <= data["level"] <= 100 and
                isinstance(data.get("previous"), int) and 0 <= data["previous"] <= 100 and
                isinstance(data.get("changed"), bool))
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
    # v13.25.12 — the last 19 verbs, each rule mirroring its handler.
    if verb == "browser_key":
        return (isinstance(data.get("keys_sent"), str) and bool(data["keys_sent"])
                and _nonempty_string(data, "action"))
    if verb == "calculate":
        r = data.get("result")
        return (_nonempty_string(data, "expression")
                and isinstance(r, (int, float)) and not isinstance(r, bool)
                and math.isfinite(r))
    if verb == "forget_recipe":
        return (data.get("forgotten") is True and _nonempty_string(data, "app")
                and _nonempty_string(data, "goal"))
    if verb == "get_clipboard":
        return (isinstance(data.get("text"), str)
                and data.get("characters") == len(data["text"]))
    if verb == "list_app_recipes":
        return (isinstance(data.get("recipes"), list)
                and data.get("count") == len(data["recipes"]))
    if verb == "list_windows":
        return (isinstance(data.get("windows"), list)
                and data.get("count") == len(data["windows"]))
    if verb == "lock_pc":
        return data.get("locked") is True
    if verb == "office_insert_text":
        return (_nonempty_string(data, "document")
                and isinstance(data.get("inserted_chars"), int)
                and not isinstance(data.get("inserted_chars"), bool)
                and data["inserted_chars"] >= 1
                and data.get("inserted_chars") == data.get("expected_chars"))
    if verb == "office_set_cell":
        return all(_nonempty_string(data, k) for k in ("workbook", "sheet", "address"))
    if verb == "office_status":
        return (all(isinstance(data.get(k), Mapping)
                    and isinstance(data[k].get("running"), bool)
                    for k in ("word", "excel"))
                and _nonempty_string(data, "via"))
    if verb == "open_folder":
        return (data.get("opened") is True and _nonempty_string(data, "folder")
                and _nonempty_string(data, "path")
                and isinstance(data.get("pid"), int)
                and not isinstance(data.get("pid"), bool) and data["pid"] > 0)
    if verb == "play_media":
        return data.get("opened") is True and isinstance(data.get("from_folder"), bool)
    if verb == "read_document":
        return (isinstance(data.get("text"), str)
                and isinstance(data.get("truncated"), bool)
                and _nonempty_string(data, "format"))
    if verb == "read_image_file":
        return (isinstance(data.get("description"), str)
                and isinstance(data.get("label"), str))
    if verb == "search_browser":
        url = data.get("url")
        return (isinstance(url, str) and url.startswith(("http://", "https://"))
                and data.get("shell_accepted") is True)
    if verb == "search_files":
        return (isinstance(data.get("matches"), list)
                and data.get("count") == len(data["matches"])
                and isinstance(data.get("truncated"), bool)
                and _nonempty_string(data, "query"))
    if verb == "set_clipboard":
        return (isinstance(data.get("characters"), int)
                and not isinstance(data.get("characters"), bool)
                and data["characters"] >= 0)
    if verb == "set_reminder":
        return (data.get("pending") is True and _nonempty_string(data, "id")
                and _nonempty_string(data, "text")
                and _nonempty_string(data, "due_at"))
    if verb == "set_window_state":
        return (data.get("applied") is True
                and data.get("state_after") in ("normal", "minimized", "maximized"))
    # v8.1 — the shapes above, enforced
    if verb == "remember_memory":
        return (_nonempty_string(data, "memory_id") and _nonempty_string(data, "text")
                and _nonempty_string(data, "kind") and data.get("saved") is True)
    if verb == "forget_memory":
        return (data.get("forgotten") is True and _nonempty_string(data, "memory_id")
                and _nonempty_string(data, "text"))
    if verb == "recall_memory":
        return (_nonempty_string(data, "query")
                and isinstance(data.get("count"), int) and not isinstance(data.get("count"), bool)
                and data["count"] >= 0 and isinstance(data.get("rows"), list))
    if verb == "adjust_volume":
        return (isinstance(data.get("level"), int) and 0 <= data["level"] <= 100
                and isinstance(data.get("previous"), int) and not isinstance(data.get("previous"), bool)
                and isinstance(data.get("requested_delta"), int)
                and not isinstance(data.get("requested_delta"), bool)
                and isinstance(data.get("applied_delta"), int)
                and not isinstance(data.get("applied_delta"), bool))
    if verb == "play_youtube":
        url = data.get("url")
        return (isinstance(url, str) and url.startswith(("http://", "https://"))
                and _nonempty_string(data, "query") and data.get("shell_accepted") is True)
    if verb == "list_browser_tabs":
        return (isinstance(data.get("windows"), list)
                and isinstance(data.get("count"), int) and not isinstance(data.get("count"), bool)
                and data["count"] >= 0)
    if verb == "get_weather":
        return (_nonempty_string(data, "location") and _nonempty_string(data, "desc")
                and isinstance(data.get("temp_c"), (int, float))
                and not isinstance(data.get("temp_c"), bool))
    if verb == "media_control":
        return (data.get("action") in {"play_pause", "next", "previous", "stop"}
                and data.get("sent") is True)
    if verb == "close_browser_tab":
        return data.get("keys_sent") == "^{w}"
    if verb == "new_browser_tab":
        return data.get("keys_sent") == "^{t}" and data.get("opened") is True
    if verb == "switch_browser_tab":
        return (data.get("direction") in {"next", "previous"}
                and _nonempty_string(data, "keys") and data.get("switched") is True)
    if verb == "system_doctor":
        return (isinstance(data.get("ok"), bool) and isinstance(data.get("problems"), list)
                and isinstance(data.get("checks"), list) and _nonempty_string(data, "summary"))
    if verb == "connect_wifi":
        return (_nonempty_string(data, "ssid") and isinstance(data.get("connected"), bool)
                and isinstance(data.get("connected_ssid"), str)
                and _nonempty_string(data, "source"))
    if verb == "list_wifi_networks":
        return (isinstance(data.get("networks"), list)
                and isinstance(data.get("count"), int) and not isinstance(data.get("count"), bool)
                and data["count"] >= 0 and _nonempty_string(data, "source"))
    if verb == "take_screenshot":
        return (_nonempty_string(data, "path")
                and all(isinstance(data.get(k), int) and not isinstance(data.get(k), bool)
                        and data[k] >= 1 for k in ("width", "height", "bytes")))
    if verb == "record_screen":
        return (_nonempty_string(data, "path") and _nonempty_string(data, "mime")
                and isinstance(data.get("frames"), int) and not isinstance(data.get("frames"), bool)
                and data["frames"] >= 0
                and isinstance(data.get("seconds"), (int, float))
                and not isinstance(data.get("seconds"), bool))
    if verb == "explain_screenshot":
        return (_nonempty_string(data, "description") and _nonempty_string(data, "path")
                and _nonempty_string(data, "label"))
    if verb == "take_screenshot" and "text" in data and not isinstance(data["text"], str):
        return False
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
        # P0.1 FIX 1 (defense in depth): for window verbs a started process
        # is not a visible/foreground window. If the evidence carries an
        # activation verdict that did not succeed, the result can never be
        # "ok" — however complete the launch shape looks. (The executor now
        # also marks such evidence verified=False; this catches any other
        # producer.) Absent activation (older backends without a verdict) is
        # the executor's verified flag's business, not decided here.
        if verb in ("open_app", "open_url", "open_windows_settings",
                    "play_youtube", "open_folder"):
            act = data.get("activation") if isinstance(data, Mapping) else None
            if isinstance(act, Mapping) and act.get("success") is not True:
                return VerifiedResult(
                    "uncertain", False,
                    "launched, but foreground activation was not verified")
        if not _valid(action_result, verb, data):
            return VerifiedResult("uncertain", False, "evidence is incomplete or has an invalid shape")
        return VerifiedResult("ok", True, "required evidence shape is present")
