-- Additive, private reporting only. Apply once after forward.sql.
create table moex_arb.arbitrage_costs (
    run text not null,
    pair text not null,
    opened_ms bigint not null,
    broker_rub numeric not null,
    exchange_clearing_rub numeric not null,
    slippage_rub numeric not null,
    funding_borrow_rub numeric not null,
    other_rub numeric not null,
    evidence text not null check (length(trim(evidence)) > 0),
    recorded_at timestamptz not null default now(),
    primary key (run,pair,opened_ms),
    foreign key (run,pair,opened_ms) references moex_arb.paper(run,pair,opened_ms),
    check (least(broker_rub,exchange_clearing_rub,slippage_rub,funding_borrow_rub,other_rub) >= 0
       and greatest(broker_rub,exchange_clearing_rub,slippage_rub,funding_borrow_rub,other_rub) < 'Infinity'::numeric)
);
alter table moex_arb.arbitrage_costs enable row level security;

create view moex_arb.arbitrage_latency with (security_invoker=true) as
select w.run, w.recorded_at, b.key as symbol, b.value->'rtt_ms' as rest_rtt_ms,
       b.value->'row_age_ms' as row_age_ms, b.value->'best_age_ms' as oldest_best_age_ms,
       b.value->'stats' as book_stats, b.value->'checks' as rest_checks,
       b.value->'failures' as failures
from moex_arb.windows w
cross join lateral jsonb_each(w.report#>'{telemetry,books}') b
where w.report ? 'models';

create view moex_arb.arbitrage_freshness with (security_invoker=true) as
select w.run, w.recorded_at, g.key as pair, g.value as gates,
       w.report#>array['telemetry','skew_ms',g.key] as skew_ms,
       (select sum(value::bigint) from jsonb_each_text(g.value)) as evaluated,
       coalesce((g.value->>'observed')::bigint,0) as passed,
       w.report#>array['models',g.key,'counts'] as model_counts
from moex_arb.windows w
cross join lateral jsonb_each(w.report#>'{telemetry,gates}') g
where w.report ? 'models';

-- All amounts are RUB per virtual round trip. Spread is embedded in bid/ask.
-- Replace the model's fee and reserve when evidenced costs are supplied.
create view moex_arb.arbitrage_profit with (security_invoker=true) as
with trades as (
    select run,pair,opened_ms,ticket->>'state' as state,
           (ticket->>'net_before_carry')::numeric as model_net_rub,
           (ticket->>'orphan_unwind_scenario')::numeric as orphan_stress_rub,
           (ticket->>'units')::numeric as units,
           (ticket->>'narrow')::boolean as narrow,
           ticket->'entry' as e,ticket->'exit' as x
    from moex_arb.paper
), gross as (
    select *, case when state='closed' then units *
      case when narrow then (x->>0)::numeric-(e->>1)::numeric+(e->>2)::numeric-(x->>3)::numeric
           else (e->>0)::numeric-(x->>1)::numeric+(x->>2)::numeric-(e->>3)::numeric end
      end as gross_rub from trades
)
select run,pair,opened_ms,state,gross_rub,model_net_rub,orphan_stress_rub,
       model_net_rub-orphan_stress_rub as model_after_stress_rub,
       gross_rub-broker_rub-exchange_clearing_rub-slippage_rub-funding_borrow_rub-other_rub
         as net_all_costs_rub,
       evidence is not null as costs_supplied
from gross left join moex_arb.arbitrage_costs using(run,pair,opened_ms);

create view moex_arb.arbitrage_summary with (security_invoker=true) as
select w.run,w.recorded_at,w.report->>'status' as status,
       w.report#>'{telemetry,messages}' as messages,
       (w.report->>'strict_rows')::bigint as strict_rows,
       (w.report->>'executable')::bigint as verified_opportunities,
       (w.report->>'eligibility_verified')::boolean as eligibility_verified,
       (w.report->>'depth_verified')::boolean as depth_verified,
       count(p.pair) filter(where p.state='closed') as closed,
       count(p.pair) filter(where p.state='unresolved') as unresolved,
       count(p.net_all_costs_rub) as fully_costed,
       count(*) filter(where p.net_all_costs_rub>0) as positive_after_costs,
       max(p.net_all_costs_rub) as best_net_rub
from moex_arb.windows w left join moex_arb.arbitrage_profit p using(run)
where w.report ? 'models'
group by w.run;

revoke all on moex_arb.arbitrage_costs, moex_arb.arbitrage_latency,
    moex_arb.arbitrage_freshness, moex_arb.arbitrage_profit, moex_arb.arbitrage_summary
    from public, anon, authenticated;
