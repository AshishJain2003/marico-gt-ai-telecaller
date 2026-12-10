"""Side records: callbacks, complaints, escalations, DNC, insights, lost demand, review flags."""
from __future__ import annotations

import sqlite3
from datetime import datetime, time, timedelta, timezone

from app.config import settings

IST = timezone(timedelta(hours=5, minutes=30))


class Records:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def callback(self, call_id: str, retailer_id: str, iso_dt: str, reason: str, requested_text: str,
                 now: datetime) -> tuple[bool, dict]:
        try:
            dt = datetime.fromisoformat(iso_dt)
        except ValueError:
            return False, {"error_code": "CALLBACK_TIME_INVALID", "hint": "Use ISO format like 2026-11-20T17:30:00+05:30."}
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        dt = dt.astimezone(IST)
        now_ist = now if now.tzinfo else now.replace(tzinfo=IST)
        h0, h1 = time.fromisoformat(settings.CALLING_HOURS_START), time.fromisoformat(settings.CALLING_HOURS_END)
        if dt <= now_ist:
            return False, {"error_code": "CALLBACK_TIME_INVALID", "hint": "That time has passed; propose a future time."}
        if not (h0 <= dt.time() <= h1):
            return False, {"error_code": "CALLBACK_TIME_INVALID",
                           "hint": f"Calls are allowed only {settings.CALLING_HOURS_START}-{settings.CALLING_HOURS_END}; ask for a time in that range."}
        if dt - now_ist > timedelta(days=14):
            return False, {"error_code": "CALLBACK_TIME_INVALID", "hint": "Callback must be within 14 days."}
        cur = self.conn.execute("INSERT INTO callbacks (call_id, retailer_id, scheduled_for, reason, requested_text, status)"
                                " VALUES (?,?,?,?,?, 'open')", (call_id, retailer_id, dt.isoformat(), reason, requested_text))
        spoken = dt.strftime("%d %b, %I:%M %p")
        return True, {"callback_id": cur.lastrowid, "scheduled_for": dt.isoformat(), "spoken_time": spoken}

    def complaint(self, call_id: str, retailer_id: str, category: str, description: str, related_sku_id: str,
                  related_txn_id: str | None, severity: str) -> dict:
        n = self.conn.execute("SELECT COUNT(*) FROM complaints").fetchone()[0] + 1
        ticket = f"CMP-{settings.AS_OF_DATE.strftime('%y%m%d')}-{n:04d}"
        self.conn.execute("INSERT INTO complaints (ticket_no, call_id, retailer_id, category, related_sku_id, related_txn_id,"
                          " description, severity, status) VALUES (?,?,?,?,?,?,?,?, 'open')",
                          (ticket, call_id, retailer_id, category, related_sku_id or None, related_txn_id, description, severity))
        sla = "within 24 hours" if severity == "high" else "within 48 hours"
        return {"ticket_no": ticket, "sla_text": f"The distributor team will contact you {sla}."}

    def escalation(self, call_id: str, retailer_id: str, reason_code: str, summary: str, urgency: str) -> dict:
        cur = self.conn.execute("INSERT INTO escalations (call_id, retailer_id, reason_code, summary, urgency, status)"
                                " VALUES (?,?,?,?,?, 'open')", (call_id, retailer_id, reason_code, summary, urgency))
        sla = {"high": "within 2 hours", "normal": "today"}.get(urgency, "within 24 hours")
        return {"escalation_id": cur.lastrowid, "sla_text": f"A sales representative will call you back {sla}."}

    def set_dnc(self, retailer_id: str, call_id: str) -> None:
        self.conn.execute("UPDATE retailer_prefs SET dnc=1, dnc_source=?, dnc_updated_at=? WHERE retailer_id=?",
                          (f"call:{call_id}", datetime.now().isoformat(), retailer_id))

    def insight(self, call_id: str, retailer_id: str, type_: str, brand: str, detail: str) -> dict:
        cur = self.conn.execute("INSERT INTO market_insights (call_id, retailer_id, type, brand, detail, ts) VALUES (?,?,?,?,?,?)",
                                (call_id, retailer_id, type_, brand, detail, datetime.now().isoformat()))
        return {"insight_id": cur.lastrowid}

    def lost_demand(self, call_id: str, retailer_id: str, distributor_id: str, sku_id: str, requested: int,
                    fulfilled: int, reason: str) -> None:
        self.conn.execute("INSERT INTO lost_demand (call_id, retailer_id, distributor_id, sku_id, qty_requested,"
                          " qty_fulfilled, reason) VALUES (?,?,?,?,?,?,?)",
                          (call_id, retailer_id, distributor_id, sku_id, requested, fulfilled, reason))

    def flag(self, call_id: str, retailer_id: str, type_: str, detail: str) -> None:
        self.conn.execute("INSERT INTO review_flags (call_id, retailer_id, type, detail) VALUES (?,?,?,?)",
                          (call_id, retailer_id, type_, detail))
