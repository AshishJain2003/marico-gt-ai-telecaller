"""Excel -> SQLite ingest with data-quality report.

Usage: python -m app.ingest
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pandas as pd

from app.config import ROOT, settings
from app.db import connect, init_schema

TABLES_TO_RESET = [
    "retailers", "retailer_prefs", "products", "purchase_history", "inventory_snapshot",
    "inventory_holds", "calls", "turns", "tool_events", "offers", "orders", "order_lines",
    "dms_outbox", "mock_dms_received", "callbacks", "complaints", "escalations",
    "market_insights", "lost_demand", "review_flags", "data_quality_issues",
]


def parse_pack(pack: str) -> tuple[float, str]:
    m = re.match(r"\s*([\d.]+)\s*([a-zA-Z]+)", pack)
    if not m:
        raise ValueError(f"Unparseable pack size: {pack!r}")
    v, u = float(m.group(1)), m.group(2).lower()
    if u in ("litre", "liter", "l"):
        return v * 1000, "ml"
    if u == "kg":
        return v * 1000, "g"
    if u in ("ml", "g"):
        return v, u
    raise ValueError(f"Unknown pack unit: {pack!r}")


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for c in df.columns:
        if df[c].dtype == object or str(df[c].dtype).startswith("str"):
            df[c] = df[c].astype(str).str.strip()
    return df


def load_sheets(xlsx: Path) -> dict[str, pd.DataFrame]:
    sheets = pd.read_excel(xlsx, sheet_name=None)
    return {k: _clean(v) for k, v in sheets.items()}


def ingest(conn: sqlite3.Connection, xlsx: Path | None = None, write_report: bool = True) -> list[dict]:
    x = load_sheets(xlsx or settings.RAW_XLSX)
    init_schema(conn)
    for t in reversed(TABLES_TO_RESET):  # children before parents (retailer_prefs -> retailers foreign key)
        conn.execute(f"DELETE FROM {t}")

    rm, rp, ph = x["Retailer_Master"], x["Retailer_Preferences"], x["Purchase_History"]
    di, pm = x["Distributor_Inventory"], x["Product_Master"]

    conn.execute("BEGIN")
    for r in rm.itertuples(index=False):
        conn.execute(
            "INSERT INTO retailers VALUES (?,?,?,?,?,?,?,?,?,?)",
            (r.Retailer_ID, r.Retailer_Name, r.City, r.State, r.Preferred_Language, r.Outlet_Type,
             r.Retailer_Segment, r.Distributor_ID, r.Synthetic_Contact_ID, int(r.Estimated_Monthly_Sales_INR)),
        )
    for r in rp.itertuples(index=False):
        ws, we = [s.strip() for s in r.Preferred_Calling_Window.split("-")]
        brands = [b.strip() for b in r.Preferred_Brands.split(",") if b.strip()]
        conn.execute(
            "INSERT INTO retailer_prefs (retailer_id, window_start, window_end, preferred_language, preferred_brands,"
            " purchase_freq_days, typical_order_value_inr, cross_sell_label, dnc, dnc_source) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (r.Retailer_ID, ws, we, r.Preferred_Language, json.dumps(brands), int(r.Purchase_Frequency_Days),
             int(r.Typical_Order_Value_INR), r.Cross_Sell_Opportunity,
             1 if str(r.Do_Not_Call_Flag).lower() == "yes" else 0,
             "source_data" if str(r.Do_Not_Call_Flag).lower() == "yes" else None),
        )
    for r in pm.itertuples(index=False):
        pv, pu = parse_pack(r.Pack_Size)
        conn.execute(
            "INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (r.SKU_ID, r.Brand, r.Product_Name, r.Pack_Size, pv, pu, r.Category, int(r.MRP_INR),
             int(r.Distributor_Billing_Price_INR), r.Selling_Unit, int(r.MOQ_Units), "[]"),
        )
    for r in ph.itertuples(index=False):
        conn.execute(
            "INSERT INTO purchase_history VALUES (?,?,?,?,?,?,?,?)",
            (r.Transaction_ID, r.Retailer_ID, r.SKU_ID, str(r.Order_Date)[:10], int(r.Last_Order_Quantity_Units),
             int(r.Previous_Order_Quantity_Units), int(r.Average_Monthly_Quantity_Units), int(r.Days_Since_Last_Order)),
        )
    for r in di.itertuples(index=False):
        conn.execute(
            "INSERT INTO inventory_snapshot VALUES (?,?,?,?,?)",
            (r.Distributor_ID, r.SKU_ID, int(r.Available_Stock_Units), r.Stock_Status, str(r.Last_Updated)[:10]),
        )
    conn.execute("COMMIT")

    issues = run_dq_checks(x)
    conn.execute("BEGIN")
    for i in issues:
        conn.execute("INSERT INTO data_quality_issues (check_name, severity, detail) VALUES (?,?,?)",
                     (i["check"], i["severity"], i["detail"]))
    conn.execute("COMMIT")
    if write_report:
        write_dq_report(issues, x)
    return issues


def run_dq_checks(x: dict[str, pd.DataFrame]) -> list[dict]:
    rm, rp, ph = x["Retailer_Master"], x["Retailer_Preferences"], x["Purchase_History"]
    di, pm, cs, readme = x["Distributor_Inventory"], x["Product_Master"], x["Call_Scenarios"], x["README"]
    out: list[dict] = []

    def add(check, sev, detail):
        out.append({"check": check, "severity": sev, "detail": detail})

    # Referential integrity (hard failures)
    orphans_r = set(ph.Retailer_ID) - set(rm.Retailer_ID)
    orphans_s = set(ph.SKU_ID) - set(pm.SKU_ID)
    if orphans_r or orphans_s:
        raise ValueError(f"Orphan keys in Purchase_History: {orphans_r or ''} {orphans_s or ''}")
    pairs = set(zip(di.Distributor_ID, di.SKU_ID))
    missing = [(d, s) for d in rm.Distributor_ID.unique() for s in pm.SKU_ID if (d, s) not in pairs]
    if missing:
        raise ValueError(f"Missing inventory rows: {missing[:5]}")

    dnc = rp[rp.Do_Not_Call_Flag.str.lower() == "yes"].merge(rm, on="Retailer_ID")
    add("dnc_retailers", "info",
        "Do-not-call retailers (never called): " + ", ".join(f"{r.Retailer_ID} {r.Retailer_Name}" for r in dnc.itertuples())
        + ". Note: R001 Sharma Traders is the retailer used in the brief's illustrative call.")

    own = ph.groupby("Retailer_ID").SKU_ID.apply(set)
    label_map = {
        "Saffola Oats cross-sell": {"P009", "P010", "P011"},
        "Livon / Set Wet personal care cross-sell": {"P012", "P013", "P014", "P015"},
        "Parachute 200 ml to 500 ml trade-up": {"P001"},
    }
    for label, skus in label_map.items():
        sub = rp[rp.Cross_Sell_Opportunity == label]
        already = sum(bool(own[r] & skus) for r in sub.Retailer_ID)
        add("cross_sell_label_conflict", "warning",
            f"'{label}': {already}/{len(sub)} retailers already buy the target SKU(s) - label used only as a weak hint.")

    h = ph.merge(pm, on="SKU_ID").merge(rp, on="Retailer_ID")
    h["mval"] = h.Average_Monthly_Quantity_Units * h.Distributor_Billing_Price_INR
    g = h.groupby("Retailer_ID").agg(mval=("mval", "sum"), tov=("Typical_Order_Value_INR", "first"),
                                     freq=("Purchase_Frequency_Days", "first"))
    g["implied"] = g.mval * g.freq / 30
    corr = g[["tov", "implied"]].corr().iloc[0, 1]
    add("typical_order_value_inconsistent", "warning",
        f"Typical_Order_Value mean INR {g.tov.mean():,.0f} vs history-implied order INR {g.implied.mean():,.0f} "
        f"(corr {corr:.2f}). TOV not used as a guardrail.")

    terr = rm.groupby("Distributor_ID").City.nunique()
    add("distributor_territory", "info",
        f"Each distributor serves {terr.min()}-{terr.max()} cities across India (e.g. D001: "
        + ", ".join(rm[rm.Distributor_ID == 'D001'].City.unique()[:5]) + ", ...). Used as given for stock checks.")

    rec = readme[readme.iloc[:, 0].str.lower() == "records"]
    claimed = rec.iloc[0, 1] if len(rec) else "n/a"
    add("readme_mismatch", "info",
        f"README claims: '{claimed}' - actual: {len(di)} inventory rows, {len(cs)} call scenarios.")

    oos = di[di.Available_Stock_Units == 0]
    hist_oos = ph.merge(rm[["Retailer_ID", "Distributor_ID"]], on="Retailer_ID").merge(
        oos[["Distributor_ID", "SKU_ID"]], on=["Distributor_ID", "SKU_ID"])
    add("out_of_stock", "info",
        f"{len(oos)} distributor-SKU pairs at zero stock; {len(hist_oos)} history lines map to an OOS SKU.")

    add("no_case_pack", "warning", "No box/case pack conversion supplied; all MOQ_Units = "
        f"{sorted(pm.MOQ_Units.unique().tolist())}. 'Box' quantities always need clarification.")

    margins = (1 - pm.Distributor_Billing_Price_INR / pm.MRP_INR).round(3).unique()
    add("uniform_margin", "info", f"Retailer margin (1 - billing/MRP) values: {sorted(margins.tolist())}.")

    ref = (pd.to_datetime(ph.Order_Date) + pd.to_timedelta(ph.Days_Since_Last_Order, unit="D")).dt.date.unique()
    add("reference_date", "info", f"Implied reference date(s) of history: {[str(d) for d in ref]}; "
        f"inventory Last_Updated: {sorted(di.Last_Updated.astype(str).str[:10].unique().tolist())}.")

    ratio = (ph.Last_Order_Quantity_Units / ph.Average_Monthly_Quantity_Units).mean()
    add("frequency_vs_quantity", "warning",
        f"Mean purchase frequency {rp.Purchase_Frequency_Days.mean():.1f} days, yet last-order qty is on average "
        f"{ratio:.2f}x the monthly average (orders look monthly). Quantity horizon uses max(freq, sku_cycle).")

    h["pref"] = h.apply(lambda r: r.Brand in [b.strip() for b in r.Preferred_Brands.split(",")], axis=1)
    add("preferred_brands_soft", "info", f"Only {h.pref.mean():.0%} of history lines are of a 'preferred' brand.")

    seg_cities = rm[rm.Retailer_Segment == "Rural / Semi-urban"].City.unique()
    add("segment_mixed", "info", "'Rural / Semi-urban' is mixed into a size dimension and appears in: "
        + ", ".join(seg_cities[:6]) + ", ...")

    lang_mm = rm.merge(rp, on="Retailer_ID")
    lang_mm = lang_mm[lang_mm.Preferred_Language_x != lang_mm.Preferred_Language_y]
    add("language_consistency", "info", f"{len(lang_mm)} language mismatches between master and preferences.")
    return out


def write_dq_report(issues: list[dict], x: dict[str, pd.DataFrame]) -> Path:
    counts = {k: len(v) for k, v in x.items()}
    lines = ["# Data quality report (generated by app/ingest.py)", "",
             "Row counts: " + ", ".join(f"{k}={v}" for k, v in counts.items()), "",
             "| # | Check | Severity | Detail |", "|---|---|---|---|"]
    for i, it in enumerate(issues, 1):
        lines.append(f"| {i} | {it['check']} | {it['severity']} | {it['detail'].replace('|', '/')} |")
    p = ROOT / "docs" / "data_quality_report.md"
    p.write_text("\n".join(lines) + "\n")
    return p


def main() -> None:
    settings.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = connect()
    issues = ingest(conn)
    n = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
         for t in ["retailers", "products", "purchase_history", "inventory_snapshot", "retailer_prefs"]}
    print("Ingested:", n)
    print(f"{len(issues)} data-quality findings -> docs/data_quality_report.md")


if __name__ == "__main__":
    main()
