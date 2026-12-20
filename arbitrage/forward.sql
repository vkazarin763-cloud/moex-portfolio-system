create schema moex_arb;
revoke all on schema moex_arb from public, anon, authenticated;
create table moex_arb.windows (
    run text primary key,
    recorded_at timestamptz not null default now(),
    report jsonb not null check (report @> '{"trade_enabled":false,"executable":0}' and report->>'run' is not distinct from run)
);
create table moex_arb.paper (
    run text references moex_arb.windows,
    pair text not null,
    opened_ms bigint not null,
    ticket jsonb not null check (ticket->>'state' in ('closed','unresolved') and ticket ? 'state'),
    primary key(run,pair,opened_ms)
);
revoke all on all tables in schema moex_arb from public, anon, authenticated;
alter table moex_arb.windows enable row level security;
alter table moex_arb.paper enable row level security;

