-- New private-by-default slots. Abort on name collisions.
create table public.lt_paper_v1 (
  slot text primary key check (slot in ('book','news','research','verified','monitor')),
  revision bigint not null default 0 check (revision >= 0),
  payload jsonb not null default '{}'::jsonb check (
    jsonb_typeof(payload) = 'object' and octet_length(payload::text) <= 524288
    and not (payload ? 'live_enabled')
  ),
  updated_at timestamptz not null default now()
);
alter table public.lt_paper_v1 enable row level security;
revoke all on public.lt_paper_v1 from public, anon, authenticated, service_role;
grant select on public.lt_paper_v1 to service_role;
grant update (revision,payload) on public.lt_paper_v1 to service_role;
insert into public.lt_paper_v1(slot) values ('book'),('news'),('research'),('verified'),('monitor');
create function public.lt_paper_v1_guard() returns trigger
language plpgsql set search_path = '' as $$
begin
  if new.revision <> old.revision + 1 or new.slot <> old.slot
     or pg_database_size(current_database()) >= 400000000 then
    raise exception 'Paper revision or capacity guard';
  end if;
  new.updated_at := now();
  return new;
end;
$$;
revoke all on function public.lt_paper_v1_guard() from public, anon, authenticated;
create trigger lt_paper_v1_guard before update on public.lt_paper_v1
for each row execute function public.lt_paper_v1_guard();
