-- Persistent quarantine/permanent exclusion state for the independent LangGraph scanner.
CREATE TABLE IF NOT EXISTS moex.research_agent_instrument_stoplist (
    symbol text PRIMARY KEY,
    instrument_type text NOT NULL DEFAULT 'unknown',
    status text NOT NULL CHECK (status IN ('quarantine', 'permanent')),
    reason text NOT NULL,
    failure_count_7d integer NOT NULL DEFAULT 0 CHECK (failure_count_7d >= 0),
    first_failure_at timestamptz NOT NULL DEFAULT now(),
    last_failure_at timestamptz NOT NULL DEFAULT now(),
    quarantine_until timestamptz,
    last_run_id bigint,
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (
        (status = 'quarantine' AND quarantine_until IS NOT NULL)
        OR status = 'permanent'
    )
);
CREATE INDEX IF NOT EXISTS research_agent_instrument_stoplist_active_idx
    ON moex.research_agent_instrument_stoplist (status, quarantine_until);
ALTER TABLE moex.research_agent_instrument_stoplist ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON moex.research_agent_instrument_stoplist FROM anon, authenticated;
