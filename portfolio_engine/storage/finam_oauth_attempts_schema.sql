-- Already applied to project hbvyrznthzpstutcriuw, 2026-12-19.
create table public.ls_finam_oauth_attempts (
 id uuid primary key default gen_random_uuid(),
 ticket_hash text unique not null check (ticket_hash ~ '^[0-9a-f]{64}$'),
 phase text not null default 'created' check (phase in ('created','prepared','started','exchanging','authorized','authorized_no_refresh','failed')),
 expires_at timestamptz not null,
 sealed text,
 state_hash text unique check (state_hash is null or state_hash ~ '^[0-9a-f]{64}$'),
 browser_hash text check (browser_hash is null or browser_hash ~ '^[0-9a-f]{64}$'),
 tool_names jsonb not null default '[]'::jsonb check (jsonb_typeof(tool_names)='array'),
 error_kind text,
 created_at timestamptz not null default now(),
 updated_at timestamptz not null default now()
);
alter table public.ls_finam_oauth_attempts enable row level security;
revoke all on public.ls_finam_oauth_attempts from public, anon, authenticated, service_role;
grant select,insert,update on public.ls_finam_oauth_attempts to service_role;
comment on table public.ls_finam_oauth_attempts is 'One-time Finam AI OAuth state; encrypted temporary credentials or encrypted tokens; never stores plaintext codes, keys or tokens. Server only.';
