-- Review before applying to the database.
BEGIN;
CREATE TABLE moex_arb.live_status (
    bot_id text PRIMARY KEY,
    saved_at timestamptz NOT NULL,
    report jsonb NOT NULL,
    CHECK (report @> '{"trade_enabled": false}'::jsonb)
);
ALTER TABLE moex_arb.live_status ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON moex_arb.live_status FROM PUBLIC, anon, authenticated;
COMMIT;
