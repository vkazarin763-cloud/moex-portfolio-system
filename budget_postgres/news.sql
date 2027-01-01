-- After install.sql @220637762611155e6a8de1720e6ae0cb07287b2b. No seed or login.
begin;
create role portfolio_news_client nologin noinherit nobypassrls;
create role portfolio_news_attestor nologin noinherit nobypassrls;
set local role portfolio_budget_owner;
set local search_path = '';
create table portfolio_budget.news_control (
 singleton boolean primary key check(singleton),
 enabled boolean not null default false,
 latched boolean not null default true,
 last_seen timestamptz not null default '-infinity'
);
insert into portfolio_budget.news_control(singleton) values(true);

-- Provisioned by trusted coordinator ONLY after a verified provider usage receipt
-- and exclusion of competing readers. All times are server-comparable UTC.
create table portfolio_budget.news_permits (
 slot text primary key check(slot ~ '^[0-9a-f]{64}$'),
 evidence text unique not null check(evidence ~ '^[0-9a-f]{64}$'),
 observed timestamptz not null,
 reset_at timestamptz not null check(reset_at>observed),
 quota integer not null check(quota between 160 and 200),
 remaining integer not null check(remaining between 160 and quota),
 owner_hash text unique check(owner_hash ~ '^[0-9a-f]{64}$'),
 claimed timestamptz,
 fence_until timestamptz,
 pages integer not null default 0 check(pages between 0 and 140),
 last_page timestamptz
);
alter table portfolio_budget.news_control enable row level security;
alter table portfolio_budget.news_control force row level security;
alter table portfolio_budget.news_permits enable row level security;
alter table portfolio_budget.news_permits force row level security;
create policy internal on portfolio_budget.news_control to portfolio_budget_owner using(true) with check(true);
create policy internal on portfolio_budget.news_permits to portfolio_budget_owner using(true) with check(true);
revoke all on portfolio_budget.news_control,portfolio_budget.news_permits
 from public,anon,authenticated,service_role,portfolio_budget_client,portfolio_news_client;

-- Private trusted receipt writer. Cannot read/modify counters, release or unlatch.
create policy attest on portfolio_budget.news_permits for insert to portfolio_news_attestor
 with check (observed<=clock_timestamp() and observed>clock_timestamp()-interval '3 seconds'
             and reset_at<=observed+interval '60 seconds' and owner_hash is null and pages=0);
grant usage on schema portfolio_budget to portfolio_news_attestor;
grant insert(slot,evidence,observed,reset_at,quota,remaining)
 on portfolio_budget.news_permits to portfolio_news_attestor;

create function portfolio_budget.news(op text, sid text, proof text, worker text, seq int)
returns boolean language plpgsql strict security definer set search_path='' as $$
declare
 c portfolio_budget.news_control%rowtype;
 p portfolio_budget.news_permits%rowtype;
 ts timestamptz;
begin
 if current_setting('transaction_isolation')<>'read committed'
    or worker !~ '^[0-9a-f]{64}$' then return false; end if;
 select * into strict c from portfolio_budget.news_control where singleton for update;
 select * into p from portfolio_budget.news_permits where slot=sid and evidence=proof for update;
 if not found then return false; end if;
 ts:=clock_timestamp();
 if (op='429' and p.owner_hash=worker) or ts<c.last_seen then
   update portfolio_budget.news_control set latched=true where singleton;
   return false;
 end if;
 if not c.enabled or c.latched or ts<p.observed or ts>=p.reset_at
    or ts>=p.observed+interval '55 seconds' then return false; end if;
 update portfolio_budget.news_control set last_seen=ts where singleton;
 if op='acquire' then
   if seq<>140 or ts>p.observed+interval '3 seconds' or p.owner_hash is not null
      or exists(select from portfolio_budget.news_permits where fence_until>ts or owner_hash=worker)
      then return false; end if;
   -- Charge the entire envelope even if response or worker is lost.
   update portfolio_budget.news_permits set owner_hash=worker,claimed=ts,
     fence_until=least(p.reset_at,p.observed+interval '55 seconds')+interval '65 seconds'
     where slot=sid;
   return true;
 end if;
 if p.owner_hash is distinct from worker then return false; end if;
 if op='check' then return true; end if;
 if op<>'page' or seq<>p.pages+1 or seq>least(140,p.remaining-20)
    or ts+interval '5 seconds'>=least(p.reset_at,p.observed+interval '55 seconds')
    or ts<p.last_page+make_interval(secs=>greatest(0.35,60.0/(p.quota-20)))
    then return false; end if;
 update portfolio_budget.news_permits set pages=seq,last_page=ts where slot=sid;
 return true;
end $$;
revoke all on function portfolio_budget.news(text,text,text,text,int)
 from public,anon,authenticated,service_role,portfolio_budget_client;
grant usage on schema portfolio_budget to portfolio_news_client;
grant execute on function portfolio_budget.news(text,text,text,text,int) to portfolio_news_client;
commit;
