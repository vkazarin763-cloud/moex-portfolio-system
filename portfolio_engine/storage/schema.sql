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
