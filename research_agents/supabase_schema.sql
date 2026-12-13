-- Isolated LangGraph research scanner storage.
-- Applied to Supabase project hbvyrznthzpstutcriuw; no production tables are changed.

CREATE TABLE IF NOT EXISTS moex.research_agent_scan_runs (
  run_id bigint PRIMARY KEY,
  created_at timestamptz NOT NULL,
  scan_status text NOT NULL,
  universe_total integer NOT NULL DEFAULT 0,
  instruments_scanned integer NOT NULL DEFAULT 0,
  history_valid_and_fresh integer NOT NULL DEFAULT 0,
  stale_or_old_history integer NOT NULL DEFAULT 0,
  errors_count integer NOT NULL DEFAULT 0,
  candidates_count integer NOT NULL DEFAULT 0,
  elapsed_seconds double precision,
  report jsonb NOT NULL,
  persisted_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS moex.research_agent_candidates (
  run_id bigint NOT NULL REFERENCES moex.research_agent_scan_runs(run_id) ON DELETE CASCADE,
  symbol text NOT NULL,
  instrument_type text NOT NULL,
  direction text NOT NULL,
  trigger text NOT NULL,
  daily_momentum_pct double precision,
  volume_ratio_20d double precision,
  breakout_reference double precision,
  daily_close double precision,
  last_h1_at timestamptz,
  last_d1_at timestamptz,
  candidate jsonb NOT NULL,
  PRIMARY KEY (run_id, symbol)
);

CREATE INDEX IF NOT EXISTS research_agent_candidates_symbol_time_idx
  ON moex.research_agent_candidates (symbol, run_id DESC);

CREATE TABLE IF NOT EXISTS moex.research_agent_scan_state (
  scanner_key text PRIMARY KEY,
  universe_fingerprint text NOT NULL,
  next_offset integer NOT NULL DEFAULT 0 CHECK (next_offset >= 0),
  updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE moex.research_agent_scan_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE moex.research_agent_candidates ENABLE ROW LEVEL SECURITY;
ALTER TABLE moex.research_agent_scan_state ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON moex.research_agent_scan_runs FROM anon, authenticated;
REVOKE ALL ON moex.research_agent_candidates FROM anon, authenticated;
REVOKE ALL ON moex.research_agent_scan_state FROM anon, authenticated;
