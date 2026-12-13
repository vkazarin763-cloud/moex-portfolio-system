-- Isolated operational audit snapshots. Does not store raw signals or credentials.
create table if not exists moex.infrastructure_audit_runs (
    run_key text primary key,
    recorded_at timestamptz not null default now(),
    report jsonb not null
);

alter table moex.infrastructure_audit_runs enable row level security;
revoke all on table moex.infrastructure_audit_runs from anon, authenticated;
grant select, insert on table moex.infrastructure_audit_runs to postgres;
