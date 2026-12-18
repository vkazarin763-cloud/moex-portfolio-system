-- Dedicated additive schema for the long-horizon equity experiment.
-- Apply only after the target Supabase project has been identified and backed up.
create table if not exists ls_portfolios (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  base_currency text not null default 'RUB',
  horizon_months integer not null default 12 check (horizon_months >= 12),
  status text not null default 'research' check (status in ('research','shadow','live','stopped')),
  created_at timestamptz not null default now()
);

create table if not exists ls_assessments (
  id uuid primary key default gen_random_uuid(),
  portfolio_id uuid references ls_portfolios(id),
  instrument text not null,
  direction text not null check (direction in ('LONG','SHORT')),
  score numeric(6,2) not null check (score between 0 and 100),
  confidence numeric(6,2) not null check (confidence between 0 and 100),
  data_quality numeric(6,2) not null check (data_quality between 0 and 100),
  thesis text not null,
  decision_at timestamptz not null,
  evidence jsonb not null default '[]'::jsonb,
  model_version text,
  created_at timestamptz not null default now()
);

create table if not exists ls_portfolio_targets (
  id uuid primary key default gen_random_uuid(),
  portfolio_id uuid not null references ls_portfolios(id),
  instrument text not null,
  direction text not null check (direction in ('LONG','SHORT')),
  target_weight numeric(10,8) not null check (target_weight between 0 and 1),
  decision_at timestamptz not null,
  unique (portfolio_id, instrument, decision_at)
);

create table if not exists ls_execution_audit (
  id uuid primary key default gen_random_uuid(),
  portfolio_id uuid references ls_portfolios(id),
  intent_id text not null unique,
  instrument text not null,
  side text not null check (side in ('BUY','SELL')),
  quantity integer not null check (quantity > 0),
  state text not null,
  detail jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);


-- Immutable point-in-time issuer financial statement snapshots.
create table if not exists ls_financial_statements (
  id uuid primary key default gen_random_uuid(),
  issuer_id text not null,
  instrument text not null,
  statement_type text not null check (statement_type in ('IFRS','RAS','unknown')),
  period_start timestamptz not null,
  period_end timestamptz not null,
  published_at timestamptz not null,
  retrieved_at timestamptz not null,
  currency text not null,
  measurement_unit text not null,
  metrics jsonb not null,
  source_url text not null,
  source_hash text not null,
  revision integer not null default 1 check (revision > 0),
  created_at timestamptz not null default now(),
  check (period_start < period_end),
  check (published_at <= retrieved_at),
  unique (instrument, statement_type, period_start, period_end, source_hash)
);
create index if not exists ls_financial_statements_pit_idx
  on ls_financial_statements (instrument, published_at, retrieved_at);


-- Read-only issuer news snapshots and hypothetical short research journal.
create table if not exists ls_news_events (
  id uuid primary key default gen_random_uuid(),
  source text not null,
  source_news_id bigint not null,
  version bigint not null check (version > 0),
  title text not null default '',
  body text not null default '',
  published_at timestamptz,
  received_at timestamptz,
  source_url text not null default '',
  language text not null default '',
  symbols text[] not null default '{}',
  deleted boolean not null default false,
  source_version bigint not null default 0,
  retrieved_at timestamptz not null default now(),
  unique (source, source_news_id, version)
);
create index if not exists ls_news_events_published_idx
  on ls_news_events (published_at desc);
create index if not exists ls_news_events_symbols_idx
  on ls_news_events using gin (symbols);

create table if not exists ls_market_snapshots (
  id uuid primary key default gen_random_uuid(),
  instrument text not null,
  board_id text not null,
  last_price numeric(20,8),
  bid numeric(20,8),
  offer numeric(20,8),
  observed_at timestamptz,
  retrieved_at timestamptz not null default now(),
  quote_age_seconds integer,
  spread_pct numeric(12,6),
  source text not null default 'MOEX_ISS',
  raw_hash text
);
create index if not exists ls_market_snapshots_instrument_time_idx
  on ls_market_snapshots (instrument, observed_at desc);

create table if not exists ls_virtual_short_trades (
  trade_id uuid primary key,
  instrument text not null,
  thesis_id text not null default '',
  opened_at timestamptz not null,
  entry_price numeric(20,8) not null check (entry_price > 0),
  quantity integer not null check (quantity > 0),
  lot_size integer not null check (lot_size > 0),
  open_fee numeric(20,8) not null default 0,
  state text not null check (state in ('OPEN','CLOSED')),
  closed_at timestamptz,
  exit_price numeric(20,8),
  close_fee numeric(20,8) not null default 0,
  gross_pnl numeric(20,8),
  net_pnl numeric(20,8),
  note text not null default '',
  created_at timestamptz not null default now(),
  check ((state = 'OPEN' and closed_at is null and exit_price is null)
      or (state = 'CLOSED' and closed_at is not null and exit_price > 0))
);
create index if not exists ls_virtual_short_trades_state_time_idx
  on ls_virtual_short_trades (state, opened_at desc);


-- Atomic idempotency key and source trace for persisted research-cycle trades.
-- Nullable for legacy rows; every newly persisted cycle trade supplies a key.
alter table ls_virtual_short_trades
  add column if not exists cycle_key text,
  add column if not exists evidence_keys text[] not null default '{}';
create unique index if not exists ls_virtual_short_trades_cycle_key_uidx
  on ls_virtual_short_trades (cycle_key);

-- The journal is server-side only. RLS stays enabled; service_role is the
-- only role granted the Data API operations required by the trusted worker.
alter table public.ls_virtual_short_trades enable row level security;
revoke all on table public.ls_virtual_short_trades from anon, authenticated;
grant insert, select on table public.ls_virtual_short_trades to service_role;


-- Append-only daily valuation snapshots. A quote can be recorded only once
-- per trade and exchange observation timestamp.
create table if not exists ls_virtual_short_marks (
  id uuid primary key default gen_random_uuid(),
  trade_id uuid not null references ls_virtual_short_trades(trade_id),
  instrument text not null,
  observed_at timestamptz not null,
  mark_price numeric(20,8) not null check (mark_price > 0),
  quantity integer not null check (quantity > 0),
  gross_pnl numeric(20,8) not null,
  open_fee numeric(20,8) not null,
  estimated_close_fee numeric(20,8) not null,
  net_pnl numeric(20,8) not null,
  source text not null,
  created_at timestamptz not null default now(),
  unique (trade_id, observed_at)
);
create index if not exists ls_virtual_short_marks_trade_time_idx
  on ls_virtual_short_marks (trade_id, observed_at desc);
-- Final table-level RLS and grants are declared below for every engine table.


-- All portfolio-engine tables are private server-side storage. RLS is enabled
-- on every table; no anon/authenticated policies are created. The trusted
-- server-side service_role is the only intended access path.
alter table public.ls_portfolios enable row level security;
alter table public.ls_assessments enable row level security;
alter table public.ls_portfolio_targets enable row level security;
alter table public.ls_execution_audit enable row level security;
alter table public.ls_financial_statements enable row level security;
alter table public.ls_news_events enable row level security;
alter table public.ls_market_snapshots enable row level security;
alter table public.ls_virtual_short_trades enable row level security;
alter table public.ls_virtual_short_marks enable row level security;

revoke all on table public.ls_portfolios, public.ls_assessments,
  public.ls_portfolio_targets, public.ls_execution_audit,
  public.ls_financial_statements, public.ls_news_events,
  public.ls_market_snapshots, public.ls_virtual_short_trades,
  public.ls_virtual_short_marks from anon, authenticated;
grant all on table public.ls_portfolios, public.ls_assessments,
  public.ls_portfolio_targets, public.ls_execution_audit,
  public.ls_financial_statements, public.ls_news_events,
  public.ls_market_snapshots, public.ls_virtual_short_trades,
  public.ls_virtual_short_marks to service_role;
