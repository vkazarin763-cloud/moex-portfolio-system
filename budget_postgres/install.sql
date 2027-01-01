-- Staged only. Run once as a reviewed role administrator on a new schema.
begin;
create role portfolio_budget_owner nologin noinherit nobypassrls;
create role portfolio_budget_client nologin noinherit nobypassrls;
grant portfolio_budget_owner to current_user;
create schema portfolio_budget authorization portfolio_budget_owner;
set local role portfolio_budget_owner;
revoke all on schema portfolio_budget from public, anon, authenticated, service_role;
alter default privileges revoke execute on functions from public;

-- Empty until a trusted operator verifies the free model, org, provider
-- reset interval, remaining limits and previous usage. One shared policy.
create table portfolio_budget.policy(
 singleton boolean primary key check(singleton),
 pin text not null check(pin ~ '^[0-9a-f]{64}$'),
 route text not null check(route ~ '^[0-9a-f]{64}$'),
 starts bigint not null, stops bigint not null check(stops>starts and stops-starts<=86400),
 calls integer not null check(calls between 1 and 60),
 tokens integer not null check(tokens between 1 and 150000),
 rpm integer not null check(rpm between 1 and 60),
 tpm integer not null check(tpm between 1 and 150000),
 last_seen bigint not null default 0, latched boolean not null default true
);
-- Only operator-provisioned slots. Never grant this insert to runners.
create table portfolio_budget.slots(
 id text primary key check(id ~ '^[0-9a-f]{64}$'),
 starts bigint unique not null, owner_hash text unique,
 exclude using gist (int8range(starts,starts+2400,'[)') with &&)
);
create table portfolio_budget.attempts(
 request text primary key, slot text not null references portfolio_budget.slots,
 stamp bigint not null, expires bigint not null,
 reserved int not null, charged bigint not null, outcome text
);
create index budget_time on portfolio_budget.attempts(stamp);
do $$
declare t text;
begin
 foreach t in array array['policy','slots','attempts'] loop
   execute format('alter table portfolio_budget.%I enable row level security',t);
   execute format('alter table portfolio_budget.%I force row level security',t);
   execute format('create policy internal on portfolio_budget.%I to portfolio_budget_owner using(true) with check(true)',t);
 end loop;
end $$;

-- Private, not in public/PostgREST. No caller-supplied clock or policy overrides.
create function portfolio_budget.apply_charge(
 op text, policy_id text, route_id text, slot_id text, cycle_id text,
 req text, amount bigint, known_at bigint, until_at bigint
) returns boolean language plpgsql security definer strict
set search_path = '' as $$
declare
 p portfolio_budget.policy%rowtype;
 s portfolio_budget.slots%rowtype;
 a portfolio_budget.attempts%rowtype;
 ts bigint;
 day_start bigint;
begin
 if current_setting('transaction_isolation') <> 'read committed'
    or req !~ '^[0-9a-f]{64}$' or cycle_id !~ '^[0-9a-f]{64}$' then return false; end if;
 -- Serialize all reservations AND settlements across sessions.
 select * into strict p from portfolio_budget.policy where singleton for update;
 ts := floor(extract(epoch from clock_timestamp()))::bigint;
 if ts<p.last_seen then return false; end if;
 update portfolio_budget.policy set last_seen=ts where singleton;
 select * into s from portfolio_budget.slots where id=slot_id;
 if not found or policy_id<>p.pin or route_id<>p.route
    or (s.owner_hash is not null and cycle_id<>s.owner_hash) then return false; end if;
 if op='reserve' then
   if p.latched or ts<p.starts or ts>=p.stops or ts<s.starts or ts>=s.starts+2400
      or known_at>ts or until_at<=ts or until_at-known_at>300
      or amount not between 1 and 37500
      or exists(select from portfolio_budget.attempts where request=req)
      then return false; end if;
   day_start := (ts+10800)/86400*86400-10800;
   if exists(
     select 1 from (values
        (ts-86400,60,150000,false),
        (day_start,30,75000,false),
        (s.starts,15,37500,true),
        (p.starts,p.calls,p.tokens,false),
        (ts-60,p.rpm,p.tpm,false)
     ) as limits(since,max_calls,max_tokens,local_slot)
     cross join lateral (
       select count(*) as n,coalesce(sum(charged),0) as used
       from portfolio_budget.attempts
       where stamp>=limits.since and (not limits.local_slot or slot=slot_id)
     ) usage where usage.n>=limits.max_calls or usage.used+amount>limits.max_tokens
   ) then return false; end if;
   update portfolio_budget.slots set owner_hash=cycle_id where id=slot_id;
   insert into portfolio_budget.attempts values
     (req,slot_id,ts,least(until_at,p.stops,s.starts+2400,ts+180),amount,amount,null);
   return true;
 end if;
 select * into a from portfolio_budget.attempts where request=req and slot=slot_id;
 if not found or a.outcome is not null or op not in ('ok','429','unknown') then return false; end if;
 if op='ok' and amount<=0 then return false; end if;
 if op='429' or amount>a.reserved then
    update portfolio_budget.policy set latched=true where singleton;
 end if;
 update portfolio_budget.attempts set
   charged=case when op='ok' then amount else reserved end,
   outcome=case when amount>a.reserved then 'overrun' else op end
 where request=req;
 return op='ok' and amount<=a.reserved and ts<a.expires and not p.latched;
end $$;
revoke all on all tables in schema portfolio_budget from public, anon, authenticated, service_role, portfolio_budget_client;
revoke all on all functions in schema portfolio_budget from public, anon, authenticated, service_role;
grant usage on schema portfolio_budget to portfolio_budget_client;
grant execute on function portfolio_budget.apply_charge(text,text,text,text,text,text,bigint,bigint,bigint)
 to portfolio_budget_client;
commit;
