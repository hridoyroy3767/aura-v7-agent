"""Named recipients (v7.1): `search_contact` — find, never invent.

`AURA_HOME/contacts.json` is the whole store: `{"contacts": [{"name", "phone",
"channel"} …]}`. No table, no new IPC op (decision: keep the shape of things that
already exist). The search rule is deliberately strict:

* zero matches  → `E_TOOL_FAILED` naming the query;
* more than one → `E_TOOL_FAILED` listing the candidates — the agent must ask,
  never pick a person for the user;
* exactly one   → the contact, with its channel.

Matching is case-insensitive on name and digit-wise on phone, so "rahim" and
"01712" both work. Nothing outside the file is consulted; a missing file is zero
contacts, reported as such — not an error and not a guess.
"""
from __future__ import annotations

import json
import os
import pathlib
from dataclasses import dataclass

from ..errors import ToolFailed

MAX_QUERY_CHARS = 80


def _default_path() -> pathlib.Path:
    home = pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura"))
    return home / "contacts.json"


@dataclass
class ContactBook:
    path: pathlib.Path | None = None      # None → AURA_HOME/contacts.json at call time

    def _file(self) -> pathlib.Path:
        return self.path if self.path is not None else _default_path()

    def load(self) -> list[dict]:
        p = self._file()
        if not p.exists():
            return []
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ToolFailed(f"contacts file unreadable: {exc}") from exc
        rows = data.get("contacts") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ToolFailed("contacts file must be an object with a 'contacts' list")
        return [r for r in rows if isinstance(r, dict) and r.get("name")]

    def search(self, name: str, platform: str | None = None) -> dict:
        """Contract shape: ``{"name", "matches": [...], "exact": bool}``.

        Zero matches → `E_TOOL_FAILED` naming the file to fix. One match → `exact`
        true. Several → `exact` false with the list: the agent asks the user which
        one, it never picks. `platform` narrows to one channel when given.
        """
        if not isinstance(name, str) or not name.strip():
            raise ToolFailed("contact name must be a non-empty string")
        if len(name) > MAX_QUERY_CHARS:
            raise ToolFailed(f"contact name longer than {MAX_QUERY_CHARS} characters")
        q = name.strip().casefold()
        q_digits = "".join(ch for ch in q if ch.isdigit())
        hits = []
        for row in self.load():
            if platform and row.get("channel") != platform:
                continue
            row_name = str(row.get("name", ""))
            phone = str(row.get("phone", ""))
            phone_digits = "".join(ch for ch in phone if ch.isdigit())
            if q in row_name.casefold() or (q_digits and q_digits in phone_digits):
                hits.append({"name": row_name, "phone": phone,
                             "channel": row.get("channel")})
        if not hits:
            raise ToolFailed(f"no contact matches {name!r}"
                             + (f" on {platform}" if platform else "")
                             + f" (add them to {self._file()})")
        return {"name": name.strip(), "matches": hits[:10],
                "exact": len(hits) == 1}
