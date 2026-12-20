create schema impulse_hunter;
revoke all on schema impulse_hunter from public, anon, authenticated;
create table impulse_hunter.sessions (
    run_key text primary key,
    recorded_at timestamptz not null default now(),
    revision text not null,
    summary jsonb not null,
    trades jsonb not null check (jsonb_typeof(trades) = 'array')
);
alter table impulse_hunter.sessions enable row level security;
revoke all on impulse_hunter.sessions from public, anon, authenticated;
