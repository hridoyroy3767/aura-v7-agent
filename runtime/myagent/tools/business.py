"""v8.0 Business Mode store (Maya-style shop counter).

A local JSON ledger for call log, udhaar khata and orders. Every write is
bounded and clamped; a corrupt file recovers to an empty ledger instead of
crashing. Nothing here dials a phone or sends a message — it is bookkeeping
only, and the desktop UI mirrors the same shapes.
"""
from __future__ import annotations

import json
import pathlib
import time
from dataclasses import dataclass


def _uid() -> str:
    return f"{int(time.time() * 1000):x}-{__import__('os').urandom(3).hex()}"


@dataclass
class BusinessStore:
    path: pathlib.Path
    max_entries: int = 200

    def _load(self) -> dict:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8")[:400_000])
        except (OSError, json.JSONDecodeError):
            raw = {}
        if not isinstance(raw, dict):
            raw = {}
        return {
            "shop_name": str(raw.get("shop_name", ""))[:60],
            "shop_phone": str(raw.get("shop_phone", ""))[:30],
            "calls": [c for c in raw.get("calls", []) if isinstance(c, dict)][: self.max_entries],
            "udhaar": [u for u in raw.get("udhaar", []) if isinstance(u, dict)][: self.max_entries],
            "orders": [o for o in raw.get("orders", []) if isinstance(o, dict)][: self.max_entries],
        }

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    # ---- shop ----
    def set_shop(self, name: str = "", phone: str = "") -> dict:
        data = self._load()
        data["shop_name"] = str(name)[:60]
        data["shop_phone"] = str(phone)[:30]
        self._save(data)
        return data

    # ---- calls ----
    def add_call(self, number: str, name: str = "", direction: str = "incoming",
                 note: str = "") -> dict:
        number = str(number).strip()[:30]
        if not number:
            raise ValueError("call number is required")
        if direction not in ("incoming", "outgoing", "missed"):
            raise ValueError("direction must be incoming|outgoing|missed")
        data = self._load()
        entry = {"id": _uid(), "number": number, "name": str(name)[:40],
                 "direction": direction, "at": int(time.time()), "note": str(note)[:200]}
        data["calls"].insert(0, entry)
        data["calls"] = data["calls"][: self.max_entries]
        self._save(data)
        return entry

    # ---- udhaar ----
    def add_udhaar(self, name: str, amount: int) -> dict:
        name = str(name).strip()[:40]
        amount = int(amount)
        if not name:
            raise ValueError("customer name is required")
        if not (0 < amount <= 10_000_000):
            raise ValueError("amount out of range")
        data = self._load()
        entry = {"id": _uid(), "name": name, "amount": amount,
                 "at": int(time.time()), "settled": False}
        data["udhaar"].insert(0, entry)
        data["udhaar"] = data["udhaar"][: self.max_entries]
        self._save(data)
        return entry

    def settle_udhaar(self, entry_id: str) -> bool:
        data = self._load()
        for entry in data["udhaar"]:
            if entry.get("id") == entry_id and not entry.get("settled"):
                entry["settled"] = True
                entry["settled_at"] = int(time.time())
                self._save(data)
                return True
        return False

    # ---- orders ----
    def add_order(self, customer: str, item: str, quantity: int = 1) -> dict:
        customer = str(customer).strip()[:40]
        item = str(item).strip()[:60]
        quantity = max(1, min(999, int(quantity)))
        if not customer or not item:
            raise ValueError("customer and item are required")
        data = self._load()
        entry = {"id": _uid(), "customer": customer, "item": item,
                 "quantity": quantity, "at": int(time.time()), "done": False}
        data["orders"].insert(0, entry)
        data["orders"] = data["orders"][: self.max_entries]
        self._save(data)
        return entry

    def toggle_order(self, entry_id: str) -> bool | None:
        data = self._load()
        for entry in data["orders"]:
            if entry.get("id") == entry_id:
                entry["done"] = not entry.get("done", False)
                self._save(data)
                return entry["done"]
        return None

    # ---- stats ----
    def stats(self) -> dict:
        data = self._load()
        due = sum(int(u.get("amount", 0)) for u in data["udhaar"] if not u.get("settled"))
        return {
            "shop_name": data["shop_name"],
            "shop_phone": data["shop_phone"],
            "calls": len(data["calls"]),
            "udhaar_due": due,
            "udhaar_open": sum(1 for u in data["udhaar"] if not u.get("settled")),
            "orders_pending": sum(1 for o in data["orders"] if not o.get("done")),
        }

    def ledger(self) -> dict:
        return self._load()
