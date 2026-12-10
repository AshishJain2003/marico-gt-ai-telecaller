"""Quantity / unit normaliser."""
from __future__ import annotations

from dataclasses import dataclass

from app.domain.repo import Product

UNIT_ENUM = ["piece", "pack", "bottle", "pouch", "sachet", "jar", "packet", "unit", "dozen", "half_dozen",
             "litre", "ml", "kg", "g", "box", "carton", "case", "peti", "strip"]
ONE_TO_ONE = {"piece", "pack", "bottle", "pouch", "sachet", "jar", "packet", "unit"}
CASE_UNITS = {"box", "carton", "case", "peti", "strip"}


@dataclass
class QtyResult:
    ok: bool
    units: int = 0
    conversion: str | None = None
    error_code: str | None = None
    hint: str = ""


def normalize(product: Product, quantity: float, unit: str, pieces_per_box: int = 0) -> QtyResult:
    if quantity is None or quantity <= 0:
        return QtyResult(False, error_code="INVALID_QTY", hint="Ask the retailer for a clear number.")
    unit = (unit or "piece").lower()
    if unit not in UNIT_ENUM:
        return QtyResult(False, error_code="NEEDS_UNIT_CLARIFICATION", hint=f"Unknown unit '{unit}'. Ask in pieces.")

    if unit in ONE_TO_ONE:
        raw, conv = quantity, None
    elif unit == "dozen":
        raw, conv = quantity * 12, "dozen=12"
    elif unit == "half_dozen":
        raw, conv = quantity * 6, "half_dozen=6"
    elif unit in CASE_UNITS:
        if not pieces_per_box or pieces_per_box <= 0:
            return QtyResult(False, error_code="NEEDS_UNIT_CLARIFICATION",
                             hint=f"Box size is not known. Ask how many pieces are in one {unit}, or ask the quantity in pieces. Do not guess.")
        raw, conv = quantity * pieces_per_box, f"retailer_stated:pieces_per_{unit}={pieces_per_box}"
    else:  # volume / weight
        base = "ml" if unit in ("litre", "ml") else "g"
        if product.pack_unit != base:
            return QtyResult(False, error_code="NEEDS_UNIT_CLARIFICATION",
                             hint=f"{product.display} is not sold by {unit}. Ask the quantity in pieces.")
        amount = quantity * (1000 if unit in ("litre", "kg") else 1)
        raw = amount / product.pack_value
        conv = f"{quantity:g} {unit} / {product.pack_size} pack"
        if abs(raw - round(raw)) > 1e-9:
            return QtyResult(False, error_code="NEEDS_UNIT_CLARIFICATION",
                             hint=f"{quantity:g} {unit} is not a whole number of {product.pack_size} packs. Ask how many packs.")
    if abs(raw - round(raw)) > 1e-9:
        return QtyResult(False, error_code="INVALID_QTY", hint="Quantity must be a whole number of units.")
    units = int(round(raw))
    if units < product.moq_units:
        return QtyResult(False, error_code="BELOW_MOQ", hint=f"Minimum order is {product.moq_units}.")
    return QtyResult(True, units, conv)
