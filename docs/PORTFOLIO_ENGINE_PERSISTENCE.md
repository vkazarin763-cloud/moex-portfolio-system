# Portfolio engine: persistent virtual-trade journal

The research cycle can persist a hypothetical short trade through
`portfolio_engine.storage.supabase_short_trade_store.SupabaseShortTradeStore`.
This is a journal adapter only. It does not submit, amend or cancel broker orders.

## Idempotency contract

- `cycle_key` is the deterministic thesis hash produced by the research cycle.
- Postgres enforces a unique index on `ls_virtual_short_trades.cycle_key`.
- The adapter performs one PostgREST insert with
  `on_conflict=cycle_key` and `resolution=ignore-duplicates`.
- A returned row means the trade was inserted. An empty response means another
  run already recorded that thesis. HTTP errors fail closed and are never
  interpreted as duplicates.
- The row retains the source evidence keys used to form the thesis.

This protects retries and concurrent workers at the database boundary. It does
not merge materially different theses for the same instrument; portfolio-level
position limits remain a separate control.

## Configuration

Set these only in a trusted server-side runtime, such as protected GitHub
Actions secrets:

- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`

The service-role credential bypasses RLS and must never be exposed to a client,
committed to Git, or printed in logs. The adapter does not log request headers.

Supabase changed the default exposure of newly created public tables in 2026.
Before enabling this adapter, verify that the table is reachable by the
server-side Data API role. If explicit grants are needed, grant only the
required table privileges to `service_role`; do not grant `anon` or
`authenticated`. Keep RLS enabled as defense in depth. See the Supabase
changelog entry on [Data API table exposure](https://supabase.com/changelog/45329-breaking-change-tables-not-exposed-to-data-and-graphql-api-automatically).

## Apply and verify

The additive SQL is in `portfolio_engine/storage/schema.sql`. It is committed
for review but is **not applied** to any Supabase project by this change.
After identifying the correct project and reviewing/backing it up, apply the
schema, then verify the unique index and perform a controlled insert/conflict
test before configuring the runtime secrets.

Live Finam execution remains disabled. This adapter persists virtual research
trades only.
