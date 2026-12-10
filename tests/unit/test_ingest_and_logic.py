"""Phase 1-2 acceptance tests: expected values for the business formulas (see docs/C_business_logic.md)."""
import pytest

from app.domain.features import sku_forecast, line_is_anomalous
from app.domain.planner import Planner, retry_time
from app.domain.brief import build_brief
from app.ingest import parse_pack


def test_row_counts(conn):
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ["retailers", "products", "purchase_history", "inventory_snapshot", "retailer_prefs"]}
    assert counts == {"retailers": 100, "products": 20, "purchase_history": 1000,
                      "inventory_snapshot": 200, "retailer_prefs": 100}


def test_dnc_and_oos(conn):
    dnc = {r[0] for r in conn.execute("SELECT retailer_id FROM retailer_prefs WHERE dnc=1")}
    assert dnc == {"R001", "R025", "R082"}
    assert conn.execute("SELECT COUNT(*) FROM inventory_snapshot WHERE available_units=0").fetchone()[0] == 16


def test_pack_parse():
    assert parse_pack("5 litre") == (5000, "ml")
    assert parse_pack("1 kg") == (1000, "g")
    assert parse_pack("40 g") == (40, "g")


def test_window_parse(repo):
    r = repo.retailers["R023"]
    assert (r.window_start, r.window_end) == ("12:00", "14:00")


def test_r023_replenishment_table(rec):
    expected = {  # sku: (on_hand, cover, horizon, rec, stock, final)
        "P007": (0.0, 0.0, 27, 6, 15, 6), "P014": (0.0, 0.0, 27, 5, 100, 5),
        "P004": (0.0, 0.0, 27, 7, 17, 7), "P001": (0.33, 5.0, 27, 1, 11, 1),
        "P003": (1.83, 11.0, 38, 4, 85, 4), "P018": (1.0, 3.33, 35.33, 10, 36, 10),
    }
    items = {i.sku_id: i for i in rec.replenishment("R023")}
    for sku, (oh, cov, hz, rq, st, fin) in expected.items():
        i = items[sku]
        assert (i.on_hand_est, i.cover_days, i.horizon_days, i.rec_qty, i.available, i.rec_final) == \
               (oh, cov, hz, rq, st, fin), sku
    # talk-track order: most depleted first
    assert [i.sku_id for i in rec.replenishment("R023")][:3] == ["P007", "P004", "P005"]  # stock_cap policy: ties on cover broken by value


def test_r070_oos_p002(rec):
    i = {i.sku_id: i for i in rec.replenishment("R070")}["P002"]
    assert i.rec_qty == 2 and i.available == 0 and i.rec_final == 0


def test_on_hand_override_changes_qty():
    f = sku_forecast("P001", last_qty=12, avg_monthly_qty=15, days_since=10, purchase_freq_days=15)
    g = sku_forecast("P001", last_qty=12, avg_monthly_qty=15, days_since=10, purchase_freq_days=15, on_hand_override=0)
    assert g.rec_qty > f.rec_qty


def test_priority_top5_and_eligibility(repo, rec):
    entries = Planner(repo, rec).score_all()
    eligible = [e for e in entries if e.eligible]
    assert len(eligible) == 97
    assert {e.retailer_id for e in entries if not e.eligible} == {"R001", "R025", "R082"}
    assert [e.retailer_id for e in eligible[:5]] == ["R074", "R069", "R080", "R011", "R033"]
    assert [e.priority for e in eligible[:5]] == [0.972, 0.962, 0.926, 0.916, 0.87]


def test_cross_sell(rec):
    top = rec.cross_sell("R023")[0]
    assert (top.sku_id, top.score, top.starter_qty, top.available) == ("P009", 0.742, 3, 171)
    assert rec.cross_sell("R070")[0].sku_id == "P007"


def test_trade_ups(rec):
    assert rec.trade_ups("R023") == []
    assert {(t.from_sku, t.to_sku) for t in rec.trade_ups("R070")} == {("P017", "P018"), ("P006", "P007"), ("P013", "P012")}


def test_substitutes(rec):
    assert [s["sku_id"] for s in rec.substitutes("D007", "P002")] == ["P001", "P003"]
    assert [s["sku_id"] for s in rec.substitutes("D006", "P001")] == ["P003", "P002"]


def test_slot_assignment_respects_windows(repo, rec):
    plan = Planner(repo, rec).plan(capacity_per_slot=4)
    for e in plan:
        if e["eligible"] and e["slot"] and e["slot"][0].isdigit():
            ws, we = e["window"].split("-")
            assert ws <= e["slot"][:5] < we


def test_brief_no_oos_suggestion(repo, rec):
    b = build_brief(repo, rec, "R070")
    assert all(t["suggested_qty"] > 0 for t in b["talk_track"])
    p002 = next(o for o in b["other_regular_items"] if o["sku_id"] == "P002")
    assert p002["stock"] == "out of stock" and p002["substitutes"][0]["sku_id"] == "P001"


def test_anomaly_rule():
    assert line_is_anomalous(50, last_qty=1, avg_monthly_qty=2, starter_qty=None)
    assert not line_is_anomalous(15, last_qty=12, avg_monthly_qty=15, starter_qty=None)


def test_retry_time():
    from datetime import datetime, time
    assert retry_time(datetime(2026, 11, 20, 12, 0), 1, time(14, 0)) == datetime(2026, 11, 20, 13, 0)
    assert retry_time(datetime(2026, 11, 20, 13, 30), 1, time(14, 0)) is None
    assert retry_time(datetime(2026, 11, 20, 12, 0), 3, time(14, 0)) is None


def test_reingest_on_populated_db_resets_cleanly(conn):
    """The console's 'Reset demo data' re-runs ingest on a live DB; foreign keys must not block it."""
    from app.ingest import ingest
    conn.execute("UPDATE retailer_prefs SET dnc=1 WHERE retailer_id='R023'")
    ingest(conn, write_report=False)
    assert conn.execute("SELECT dnc FROM retailer_prefs WHERE retailer_id='R023'").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM retailers").fetchone()[0] == 100
