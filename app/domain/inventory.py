"""Live availability with per-call holds.

live_available(d, s) = snapshot - committed holds - active (unexpired) holds of OTHER calls.
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta

from app.config import settings
from app.db import tx


def _now() -> datetime:
    return datetime.now()


class Inventory:
    def __init__(self, conn: sqlite3.Connection, ttl_minutes: int | None = None):
        self.conn = conn
        self.ttl = timedelta(minutes=ttl_minutes if ttl_minutes is not None else settings.HOLD_TTL_MINUTES)

    def snapshot(self, distributor_id: str, sku_id: str) -> int:
        r = self.conn.execute("SELECT available_units FROM inventory_snapshot WHERE distributor_id=? AND sku_id=?",
                              (distributor_id, sku_id)).fetchone()
        return int(r[0]) if r else 0

    def live_available(self, distributor_id: str, sku_id: str, exclude_call: str | None = None) -> int:
        now = _now().isoformat()
        held = self.conn.execute(
            "SELECT COALESCE(SUM(qty),0) FROM inventory_holds WHERE distributor_id=? AND sku_id=? AND call_id IS NOT ?"
            " AND (status='committed' OR (status='active' AND expires_at > ?))",
            (distributor_id, sku_id, exclude_call, now)).fetchone()[0]
        return max(0, self.snapshot(distributor_id, sku_id) - int(held))

    def status_label(self, available: int) -> str:
        if available <= 0:
            return "out_of_stock"
        if available <= 15:
            return "low"
        return "available"

    def set_hold(self, call_id: str, distributor_id: str, sku_id: str, qty: int) -> None:
        """Upsert this call's active hold for the SKU (qty 0 releases). Caller validates qty <= available."""
        exp = (_now() + self.ttl).isoformat()
        with tx(self.conn):
            self.conn.execute("UPDATE inventory_holds SET status='released' WHERE call_id=? AND distributor_id=?"
                              " AND sku_id=? AND status='active'", (call_id, distributor_id, sku_id))
            if qty > 0:
                self.conn.execute("INSERT INTO inventory_holds VALUES (?,?,?,?,?,?, 'active')",
                                  (uuid.uuid4().hex, call_id, distributor_id, sku_id, qty, exp))

    def refresh(self, call_id: str) -> None:
        exp = (_now() + self.ttl).isoformat()
        self.conn.execute("UPDATE inventory_holds SET expires_at=? WHERE call_id=? AND status='active'", (exp, call_id))

    def holds_valid(self, call_id: str, lines: dict[str, int], distributor_id: str) -> list[str]:
        """Return SKUs whose active hold is missing/expired AND no longer fits availability."""
        bad = []
        now = _now().isoformat()
        for sku, qty in lines.items():
            r = self.conn.execute("SELECT qty FROM inventory_holds WHERE call_id=? AND sku_id=? AND status='active'"
                                  " AND expires_at > ?", (call_id, sku, now)).fetchone()
            if (not r or r[0] < qty) and self.live_available(distributor_id, sku, exclude_call=call_id) < qty:
                bad.append(sku)
        return bad

    def commit(self, call_id: str, distributor_id: str, lines: dict[str, int]) -> None:
        """Turn this call's holds into committed stock reductions (inside caller's tx)."""
        self.conn.execute("UPDATE inventory_holds SET status='released' WHERE call_id=? AND status='active'",
                          (call_id,))
        for sku, qty in lines.items():
            self.conn.execute("INSERT INTO inventory_holds VALUES (?,?,?,?,?,?, 'committed')",
                              (uuid.uuid4().hex, call_id, distributor_id, sku, qty, "9999-12-31"))

    def release_all(self, call_id: str) -> None:
        self.conn.execute("UPDATE inventory_holds SET status='released' WHERE call_id=? AND status='active'",
                          (call_id,))
