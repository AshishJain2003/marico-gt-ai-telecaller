CREATE TABLE IF NOT EXISTS retailers (retailer_id TEXT PRIMARY KEY, name TEXT, city TEXT, state TEXT,
  preferred_language TEXT, outlet_type TEXT, segment TEXT, distributor_id TEXT NOT NULL,
  contact_id TEXT, est_monthly_sales_inr INTEGER);
CREATE TABLE IF NOT EXISTS retailer_prefs (retailer_id TEXT PRIMARY KEY REFERENCES retailers,
  window_start TEXT, window_end TEXT, preferred_language TEXT, preferred_brands TEXT,
  purchase_freq_days INTEGER, typical_order_value_inr INTEGER, cross_sell_label TEXT,
  dnc INTEGER NOT NULL DEFAULT 0, dnc_source TEXT, dnc_updated_at TEXT);
CREATE TABLE IF NOT EXISTS products (sku_id TEXT PRIMARY KEY, brand TEXT, product_name TEXT, pack_size TEXT,
  pack_value REAL, pack_unit TEXT, category TEXT, mrp_inr INTEGER,
  billing_price_inr INTEGER, selling_unit TEXT, moq_units INTEGER, aliases TEXT);
CREATE TABLE IF NOT EXISTS purchase_history (txn_id TEXT PRIMARY KEY, retailer_id TEXT, sku_id TEXT,
  order_date TEXT, last_qty INTEGER, prev_qty INTEGER, avg_monthly_qty INTEGER,
  days_since_last_order INTEGER, UNIQUE(retailer_id, sku_id));
CREATE TABLE IF NOT EXISTS inventory_snapshot (distributor_id TEXT, sku_id TEXT, available_units INTEGER,
  status TEXT, last_updated TEXT, PRIMARY KEY(distributor_id, sku_id));
CREATE TABLE IF NOT EXISTS inventory_holds (hold_id TEXT PRIMARY KEY, call_id TEXT, distributor_id TEXT,
  sku_id TEXT, qty INTEGER, expires_at TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS calls (call_id TEXT PRIMARY KEY, retailer_id TEXT, mode TEXT, started_at TEXT,
  ended_at TEXT, start_language TEXT, languages_used TEXT, outcome TEXT, summary TEXT,
  verified INTEGER DEFAULT 0, speaker_role TEXT, input_tokens INTEGER DEFAULT 0,
  output_tokens INTEGER DEFAULT 0, cache_read_tokens INTEGER DEFAULT 0,
  cache_write_tokens INTEGER DEFAULT 0, stt_seconds REAL DEFAULT 0, tts_chars INTEGER DEFAULT 0,
  est_cost_inr REAL, qa_score REAL, post_call TEXT);
CREATE TABLE IF NOT EXISTS turns (call_id TEXT, idx INTEGER, role TEXT, text TEXT, lang TEXT, stt_conf REAL,
  ts TEXT, latency_ms INTEGER, PRIMARY KEY(call_id, idx));
CREATE TABLE IF NOT EXISTS tool_events (call_id TEXT, seq INTEGER, turn_idx INTEGER, tool TEXT, input TEXT,
  result TEXT, ok INTEGER, error_code TEXT, latency_ms INTEGER, PRIMARY KEY(call_id, seq));
CREATE TABLE IF NOT EXISTS offers (call_id TEXT, sku_id TEXT, kind TEXT, accepted INTEGER, ts TEXT);
CREATE TABLE IF NOT EXISTS orders (order_id TEXT PRIMARY KEY, call_id TEXT UNIQUE, retailer_id TEXT,
  distributor_id TEXT, status TEXT, total_value_inr INTEGER, readback_version INTEGER,
  confirmed_at TEXT, confirmation_utterance TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS order_lines (order_id TEXT, line_no INTEGER, sku_id TEXT, qty_units INTEGER,
  unit_price_inr INTEGER, line_value_inr INTEGER, source TEXT, requested_text TEXT,
  unit_conversion TEXT, capped_from INTEGER, PRIMARY KEY(order_id, line_no));
CREATE TABLE IF NOT EXISTS dms_outbox (order_id TEXT PRIMARY KEY, payload TEXT, status TEXT, attempts INTEGER,
  last_error TEXT, dms_ref TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS mock_dms_received (idempotency_key TEXT PRIMARY KEY, dms_ref TEXT, payload TEXT, received_at TEXT);
CREATE TABLE IF NOT EXISTS callbacks (id INTEGER PRIMARY KEY, call_id TEXT, retailer_id TEXT, scheduled_for TEXT,
  reason TEXT, requested_text TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS complaints (id INTEGER PRIMARY KEY, ticket_no TEXT UNIQUE, call_id TEXT, retailer_id TEXT,
  category TEXT, related_sku_id TEXT, related_txn_id TEXT, description TEXT, severity TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS escalations (id INTEGER PRIMARY KEY, call_id TEXT, retailer_id TEXT, reason_code TEXT,
  summary TEXT, urgency TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS market_insights (id INTEGER PRIMARY KEY, call_id TEXT, retailer_id TEXT, type TEXT,
  brand TEXT, detail TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS lost_demand (id INTEGER PRIMARY KEY, call_id TEXT, retailer_id TEXT, distributor_id TEXT,
  sku_id TEXT, qty_requested INTEGER, qty_fulfilled INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS review_flags (id INTEGER PRIMARY KEY, call_id TEXT, retailer_id TEXT, type TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS data_quality_issues (id INTEGER PRIMARY KEY, check_name TEXT, severity TEXT, detail TEXT);
