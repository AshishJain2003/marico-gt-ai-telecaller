"""Read-mostly reference data loaded from SQLite (small dataset -> cached in memory)."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from functools import cached_property

from app.db import rows


@dataclass(frozen=True)
class Product:
    sku_id: str
    brand: str
    product_name: str
    pack_size: str
    pack_value: float
    pack_unit: str
    category: str
    mrp_inr: int
    billing_price_inr: int
    selling_unit: str
    moq_units: int

    @property
    def display(self) -> str:
        return f"{self.product_name} {self.pack_size}"

    @property
    def margin_inr(self) -> int:
        return self.mrp_inr - self.billing_price_inr


@dataclass(frozen=True)
class Retailer:
    retailer_id: str
    name: str
    city: str
    state: str
    preferred_language: str
    outlet_type: str
    segment: str
    distributor_id: str
    contact_id: str
    est_monthly_sales_inr: int
    window_start: str
    window_end: str
    preferred_brands: tuple[str, ...]
    purchase_freq_days: int
    typical_order_value_inr: int
    cross_sell_label: str


@dataclass(frozen=True)
class HistoryLine:
    txn_id: str
    retailer_id: str
    sku_id: str
    order_date: str
    last_qty: int
    prev_qty: int
    avg_monthly_qty: int
    days_since_last_order: int


@dataclass
class Repo:
    conn: sqlite3.Connection
    _cache: dict = field(default_factory=dict)

    @cached_property
    def products(self) -> dict[str, Product]:
        return {r["sku_id"]: Product(**{k: r[k] for k in Product.__dataclass_fields__})
                for r in rows(self.conn, "SELECT * FROM products ORDER BY sku_id")}

    @cached_property
    def retailers(self) -> dict[str, Retailer]:
        out = {}
        for r in rows(self.conn, "SELECT r.*, p.window_start, p.window_end, p.preferred_brands, p.purchase_freq_days,"
                                 " p.typical_order_value_inr, p.cross_sell_label FROM retailers r"
                                 " JOIN retailer_prefs p USING(retailer_id) ORDER BY retailer_id"):
            r["preferred_brands"] = tuple(json.loads(r["preferred_brands"]))
            out[r["retailer_id"]] = Retailer(**{k: r[k] for k in Retailer.__dataclass_fields__})
        return out

    @cached_property
    def history(self) -> dict[str, list[HistoryLine]]:
        out: dict[str, list[HistoryLine]] = {}
        for r in rows(self.conn, "SELECT * FROM purchase_history ORDER BY retailer_id, sku_id"):
            out.setdefault(r["retailer_id"], []).append(HistoryLine(**r))
        return out

    @cached_property
    def snapshot(self) -> dict[tuple[str, str], int]:
        return {(r["distributor_id"], r["sku_id"]): r["available_units"]
                for r in rows(self.conn, "SELECT * FROM inventory_snapshot")}

    # Dynamic (not cached)
    def is_dnc(self, retailer_id: str) -> bool:
        r = self.conn.execute("SELECT dnc FROM retailer_prefs WHERE retailer_id=?", (retailer_id,)).fetchone()
        return bool(r and r[0])

    def owned_skus(self, retailer_id: str) -> set[str]:
        return {h.sku_id for h in self.history.get(retailer_id, [])}

    def history_line(self, retailer_id: str, sku_id: str) -> HistoryLine | None:
        for h in self.history.get(retailer_id, []):
            if h.sku_id == sku_id:
                return h
        return None
