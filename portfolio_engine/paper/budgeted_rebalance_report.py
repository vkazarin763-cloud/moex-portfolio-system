"""Constrained, read-only reweighting sensitivity of an archived PAPER book.

Only aggregate structural effects are returned. This is not a forecast,
recommendation, rebalance instruction, or order/quantity generator.
"""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from decimal import Decimal as D, ROUND_CEILING
from hashlib import sha256
import json
from pathlib import Path

from .stress_report import dec, aware, require_paper
from .structure_report import groups, summary, near, rub, pct, EPS, CENT
from .quote_synchronization import audit_archived

BUDGET_PCTS = (D(1), D(3), D(5))
MAX_STEPS = 300
# These bounds are research assumptions, not portfolio policy or executable limits.
AMOUNT_MULTIPLIER_LOWER = D('.5')
AMOUNT_MULTIPLIER_UPPER = D(2)


def exposures(positions, amounts):
    issuer, group, inets, gnets = (defaultdict(lambda: D(0)) for _ in range(4))
    for t,(i,g,s,_) in positions.items():
        a = amounts[t]
        issuer[i] += a
        group[g] += a
        inets[i] += s*a
        gnets[g] += s*a
    return issuer,group,inets,gnets


def score(expos):
    return sum((v*v for d in expos[:2] for v in d.values()),D(0))


def budgeted(positions, mutable, budget):
    """Deterministic pair-transfer heuristic, not a global optimizer.
    Keep the observed sides, total long and short gross, all symbols, and
    frozen marks unchanged; bound the *path* not only net turnover.
    """
    base = {t:p[3] for t,p in positions.items()}
    if not base or budget<0 or not set(mutable)<=base.keys() or any(
            positions[t][2]!=1 for t in mutable):
        raise ValueError("invalid_bounds")
    # Short borrowing capacity is unverified: all shorts are immutable.
    m = sorted(mutable)
    out = dict(base)
    before = exposures(positions,base)
    imax,gmax = (max(d.values()) for d in before[:2])
    inmax,gnmax = (max(abs(v) for v in d.values()) for d in before[2:])
    lower = {t:a*AMOUNT_MULTIPLIER_LOWER for t,a in base.items()}
    upper = {t:a*AMOUNT_MULTIPLIER_UPPER for t,a in base.items()}
    used = D(0)
    steps = 0
    initial = score(before)
    while budget-used>EPS and steps<MAX_STEPS:
        ie,ge,ine,gne = exposures(positions,out)
        best = None
        for donor in m:
            di,dg,_,_ = positions[donor]
            for receiver in m:
                if donor==receiver: continue
                ri,rg,_,_ = positions[receiver]
                d = min(budget-used,out[donor]-lower[donor],upper[receiver]-out[receiver])
                diff,count = D(0),0
                if di!=ri:
                    diff += ie[di]-ie[ri]; count += 1
                    # Preserve ceilings of both gross and absolute signed exposures.
                    d = min(d,imax-ie[ri],inmax-ine[ri],inmax+ine[di])
                if dg!=rg:
                    diff += ge[dg]-ge[rg]; count += 1
                    d = min(d,gmax-ge[rg],gnmax-gne[rg],gnmax+gne[dg])
                if not count or diff<=EPS: continue
                d = min(d,diff/(2*count))
                if d<=EPS: continue
                gain=2*d*(diff-count*d)
                if gain<=EPS: continue
                # Sorted loop gives lexical tie breaking, independent of input order.
                if best is None or gain>best[0]+EPS:
                    best=(gain,donor,receiver,d)
        if best is None: break
        _,donor,receiver,d=best
        out[donor]-=d;out[receiver]+=d;used+=d;steps+=1
    end = exposures(positions,out)
    if (not near(sum(base.values()),sum(out.values()))
        or any(out[t]!=base[t] for t in base if t not in mutable)
        or any(out[t]+EPS<lower[t] or out[t]>upper[t]+EPS for t in mutable)
        or score(end)>initial+EPS or used>budget+EPS
        or max(end[0].values())>imax+EPS or max(end[1].values())>gmax+EPS
        or max(abs(v) for v in end[2].values())>inmax+EPS
        or max(abs(v) for v in end[3].values())>gnmax+EPS):
        raise ValueError("rebalance_constraints")
    actual=sum((out[t]-a for t,a in base.items() if out[t]>a),D(0))
    if actual>used+EPS or not near(actual,sum((a-out[t] for t,a in base.items() if a>out[t]),D(0))):
        raise ValueError("rebalance_turnover")
    return out,used,steps,initial-score(end)


def mark_cost(positions, out, risk, checked):
    """Upper rounded exchange/broker estimate using the archived bid/ask for
    *fractional* signed long mark differences; no share count output."""
    raw = risk["costs"]
    supported = (dec(raw["sell_broker_pct"])==D(".28") and dec(raw["buy_broker_pct"])==0
                 and dec(raw["exchange_taker_pct_each_side"])==D(".03"))
    def ceil(v,rate,floor=D(0)):
        return max(floor,(v*rate).quantize(CENT,rounding=ROUND_CEILING))
    buy_at_ask,sell_at_bid,spread,broker,exchange=D(0),D(0),D(0),D(0),D(0)
    affected=0
    for t,p in positions.items():
        d=out[t]-p[3]
        if abs(d)<=EPS: continue
        if p[2]!=1 or not checked[t]["strict_quote_at_cycle"]:
            raise ValueError("changed_noneligible_mark")
        q=checked[t]["quote_at_cycle"]
        bid,ask=dec(q["bid"]),dec(q["ask"])
        # The model mark is the bid for all mutable longs.
        if d>0:
            notional=d*ask/bid
            spread+=notional-d
            buy_at_ask+=notional
        else:
            notional=-d;sell_at_bid+=notional
            if supported: broker+=ceil(notional,D(".0028"))
        if supported:
            exchange+=ceil(notional,D(".0001725"),CENT)+ceil(notional,D(".0001275"),CENT)
        affected+=1
    if not near(buy_at_ask-sell_at_bid,spread):
        raise ValueError("cost_notional_mismatch")
    total=broker+exchange+spread if supported else None
    return dict(affected_position_count=affected,one_way_model_mark_rub=rub(sell_at_bid),
                two_way_model_mark_rub=rub(sell_at_bid*2),
                spread_increment_if_archived_bid_ask_reused_rub=rub(spread),
                estimated_broker_rub=rub(broker) if supported else None,
                estimated_exchange_rub=rub(exchange) if supported else None,
                estimated_total_increment_rub=rub(total) if total is not None else None,
                tariff_source=raw.get("tariff_source"),exchange_source=raw.get("exchange_source"),
                excluded=["depth_and_impact","unobserved_slippage","tax","future_quotes","short_borrow",
                          "lot_rounding_and_cash_constraints"])


def evidence_guard(row):
    assessment=(row.get("current_reporting_scope") or {}).get("assessment") or {}
    return (len(row.get("tickers",()))==1
            and row.get("primary_numeric") is True
            and row.get("effective_period_current") is True
            and row.get("evidence_tier")=="historical_primary_numeric"
            and assessment.get("basis")=="ifrs_basis_assertion_observed"
            and assessment.get("review") in ("explicit_unmodified_text","review_text_no_qualification_detected")
            and not assessment.get("unconfirmed_ocr_signals")
            and not row.get("scope_next_action"))


def audit(paper, ledger, risk, quotes, quality, valuation=None, ledger_sha=None):
    pos,base,stale=groups(paper,ledger,risk)
    if not pos: raise ValueError("empty_portfolio")
    # Recompute raw archived quote decision instead of trusting a supplied eligibility label.
    quote_audit=audit_archived(paper,quotes,quality)
    checked={r["ticker"]:r for r in quote_audit["rows"]}
    if set(checked)!=set(pos):raise ValueError("quote_coverage_mismatch")
    by_ticker={t:r for r in ledger["rows"] for t in r["tickers"]}
    prices={t:p[3] for t,p in pos.items()}
    gross=sum(prices.values())
    if gross<=0:raise ValueError("invalid_gross")
    blocked=Counter()
    quote_only=set()
    guarded=set()
    for t,p in pos.items():
        q=checked[t]
        mark=paper["book"]["positions"][t]
        if p[2]<0:
            blocked["short_borrow_capacity_unverified"]+=1
        elif (not q["strict_quote_at_cycle"] or t in stale
              or mark.get("mark_quality")!="execution_fresh"
              or dec(mark["mark"])!=dec(q["quote_at_cycle"]["bid"])):
            blocked["quote_not_strict_or_mark_not_fresh"]+=1
        elif p[1]=="unknown":
            blocked["research_group_unclassified"]+=1
        else:
            quote_only.add(t)
            if evidence_guard(by_ticker[t]):guarded.add(t)
    # Conditional valuations are not verified expectations. Even a claimed
    # fair-value field requires separate proof outside this module; never tilt.
    observed_verified=0
    if valuation is not None:
        require_paper(valuation)
        if (aware(valuation["paper_observed_at"])!=aware(paper["observed_at"])
            or valuation["ledger_sha256"]!=ledger_sha
            or valuation["as_of"]!=ledger["as_of"]):
            raise ValueError("valuation_lineage")
        if len(valuation["rows"])!=len(ledger["rows"]):raise ValueError("valuation_coverage")
        vmap={r["issuer"]:r for r in valuation["rows"]}
        if len(vmap)!=len(valuation["rows"]) or set(vmap)!={r["issuer"] for r in ledger["rows"]}:
            raise ValueError("valuation_issuer_identity")
        for r in ledger["rows"]:
            v=vmap[r["issuer"]]
            if (v["tickers"]!=r["tickers"] or dec(v["gross_mark_rub"])!=dec(r["gross_mark_rub"])
                or v["effective_period"]!=r["effective_period"]):
                raise ValueError("valuation_position_identity")
            observed_verified+=int(v.get("verified_fair_value_rub") is not None)
            # Preserve structural-event/other scope blockers; a missing scenario
            # packet alone cannot invalidate a pure historical risk sensitivity.
            if any(b!="missing_reviewed_scenario_packet" for b in v["blockers"]):
                guarded.difference_update(r["tickers"])
        if valuation["summary"]["verified_valuations"]!=observed_verified:
            raise ValueError("valuation_count")
    current=summary(pos,prices,base)
    def brief(s):
        return dict(gross_rub=s["gross_rub"],long_rub=s["long_rub"],short_rub=s["short_rub"],
            net_rub=s["net_rub"],issuer_hhi=s["issuer"]["hhi"],
            group_hhi=s["research_group"]["hhi"],
            max_issuer_weight_pct=s["issuer"]["max_weight_pct"],
            max_group_weight_pct=s["research_group"]["max_weight_pct"],
            worst_issuer_20pct_shock_rub=s["worst_single_issuer_symmetric_shock"]["delta_rub"],
            worst_group_20pct_shock_rub=s["worst_single_group_symmetric_shock"]["delta_rub"])
    cases=[]
    for mode,allowed in (("archived_quote_only",quote_only),("archived_quote_and_reporting_guard",guarded)):
        frozen={t:a for t,a in prices.items() if t not in allowed}
        f=exposures(pos,{t:frozen.get(t,D(0)) for t in prices})
        floors=dict(frozen_largest_issuer_gross_pct=pct(max(f[0].values()),gross),
                    frozen_largest_group_gross_pct=pct(max(f[1].values()),gross))
        for percentage in BUDGET_PCTS:
            budget=gross*percentage/100
            out,used,steps,gain=budgeted(pos,allowed,budget)
            s=summary(pos,out,base)
            cost=mark_cost(pos,out,risk,checked)
            cases.append(dict(mode=mode,status="hypothetical_only" if steps else "no_feasible_risk_reduction",
                max_path_turnover_pct_of_gross=str(percentage),budget_rub=rub(budget),
                actual_path_turnover_rub=rub(used),steps=steps,step_limit_reached=steps==MAX_STEPS,
                mutable_existing_long_count=len(allowed),frozen_count=len(pos)-len(allowed),
                frozen_gross_rub=rub(sum(frozen.values(),D(0))),concentration_floors=floors,
                risk_structure=brief(s),cost=cost))
    return dict(research_only=True,trading_enabled=False,execution_allowed=False,
        source_observed_at=paper["observed_at"],position_count=len(pos),
        status="archived_mark_sensitivity_not_current_rebalance",
        strict_quote_at_cycle_count=quote_audit["summary"]["strict_quote_at_cycle"],
        independently_full_sync_verified=False,blocked_long_or_short_reason_counts=dict(blocked),
        additional_reporting_guard_frozen_count=len(quote_only)-len(guarded),
        baseline=brief(current),scenarios=cases,
        fundamental_return_tilt=dict(status="blocked_no_verified_forward_return_and_common_benchmark",
             verified_valuation_fields_observed=observed_verified,
             source_status="validated_archive_identity_only" if valuation is not None else "unavailable",
             expected_return_estimate=None),
        assumptions=dict(per_position_model_mark_multiplier=[str(AMOUNT_MULTIPLIER_LOWER),str(AMOUNT_MULTIPLIER_UPPER)],
            fixed_long_short_gross_and_instruments=True,all_short_exposures_immutable=True,
            optimize="heuristic issuer_and_provisional_research_group_squared_gross_exposure",
            maximum_path_turnover_pct_of_gross=[str(x) for x in BUDGET_PCTS]),
        limitations=["no_current_quotes_or_orders","no_lot_quantities_or_prices_for_execution",
          "risk_only_concentration_proxy_not_return_prediction","no_fundamental_or_benchmark_signal_used",
          "strict_archived_quote_may_lack_separate_bid_ask_source_times",
          "reporting_guard_is_historical_screen_not_audited_full_assurance",
          "worst_shocks_are_conditional_symmetric_20pct_price_moves_not_risk_bounds",
          "baseline_gross_fixed_before_incremental_fees","no_expected_return_or_covariance_estimate",
          "path_budget_and_bounds_are_hypothetical_assumptions_not_policy"])


def run(root,ledger_path,output,valuation_path=None):
    paths={"paper":root/"experimental-paper.json","quotes":root/"experimental-quotes.json",
           "quality":root/"portfolio-quality.json","risk":root/"portfolio-risk-cost.json",
           "ledger":ledger_path}
    if valuation_path:paths["valuation"]=valuation_path
    if output.resolve() in {p.resolve() for p in paths.values()}:
        raise ValueError("cannot_overwrite_input")
    raw={k:p.read_bytes() for k,p in paths.items()}
    hashes={k:sha256(x).hexdigest() for k,x in raw.items()}
    report=audit(**{k:json.loads(x) for k,x in raw.items()},ledger_sha=hashes["ledger"])
    report["input_sha256"]=hashes
    output.write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+"\n")
    print("BUDGETED REBALANCE RESEARCH",report["position_count"],report["strict_quote_at_cycle_count"])
    for s in report["scenarios"]:
        print(s["mode"],s["max_path_turnover_pct_of_gross"],"turnover",s["cost"]["one_way_model_mark_rub"],
              "max issuer/group",s["risk_structure"]["max_issuer_weight_pct"],s["risk_structure"]["max_group_weight_pct"],
              "cost estimate",s["cost"]["estimated_total_increment_rub"])
    return report


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--ledger",type=Path,required=True)
    p.add_argument("--valuation",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    run(a.root,a.ledger,a.output,a.valuation)
