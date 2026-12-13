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


-- Isolated forward outcome journal for LangGraph filter observations.
CREATE TABLE IF NOT EXISTS moex.research_agent_filter_observations (
  observation_key text PRIMARY KEY,
  first_run_id bigint NOT NULL REFERENCES moex.research_agent_scan_runs(run_id) ON DELETE CASCADE,
  symbol text NOT NULL,
  instrument_type text NOT NULL,
  direction text NOT NULL CHECK (direction IN ('LONG', 'SHORT')),
  trigger text NOT NULL,
  rejected_at text,
  rejection_reason text,
  observed_at timestamptz NOT NULL,
  observed_h1_at timestamptz NOT NULL,
  reference_price double precision NOT NULL CHECK (reference_price > 0),
  reference_source text NOT NULL DEFAULT 'last_closed_h1_close',
  market_snapshot jsonb NOT NULL DEFAULT '{}'::jsonb,
  ai_status text,
  outcomes jsonb NOT NULL DEFAULT '{}'::jsonb,
  completed_horizons integer[] NOT NULL DEFAULT ARRAY[]::integer[],
  last_checked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS research_agent_filter_observations_pending_idx
  ON moex.research_agent_filter_observations (observed_h1_at, symbol)
  WHERE cardinality(completed_horizons) < 4;
CREATE INDEX IF NOT EXISTS research_agent_filter_observations_symbol_time_idx
  ON moex.research_agent_filter_observations (symbol, observed_h1_at DESC);
ALTER TABLE moex.research_agent_filter_observations ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON moex.research_agent_filter_observations FROM anon, authenticated;
