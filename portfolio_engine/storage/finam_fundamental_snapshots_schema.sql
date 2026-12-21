create table public.ls_finam_fundamental_snapshots (
ticker text not null check (ticker ~ '^[A-Z0-9]{1,16}$'),
as_of_date date not null,
retrieved_at timestamptz not null default now(),
source_run_id bigint not null,
metrics jsonb not null check (jsonb_typeof(metrics)='object' and metrics->>'currency'='RUB'),
verification_status text not null default 'unverified' check (verification_status='unverified'),
primary key(ticker,as_of_date,source_run_id)
);
alter table public.ls_finam_fundamental_snapshots enable row level security;
revoke all on public.ls_finam_fundamental_snapshots from public, anon, authenticated, service_role;
grant select,insert on public.ls_finam_fundamental_snapshots to service_role;