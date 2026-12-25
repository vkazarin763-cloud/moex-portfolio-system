"""Hypothetical paper-book weight structures; never positions, orders or advice.

Keep existing tickers, direction and marked gross by direction unchanged.
Research route is a provisional grouping, not a verified industry taxonomy.
"""
from collections import defaultdict
from datetime import datetime, date, timedelta, timezone
from decimal import Decimal as D, ROUND_CEILING
from math import sqrt, isfinite
from pathlib import Path
import argparse
import hashlib
import json
import re
from .stress_report import dec, aware, require_paper


EPS = D(".00000001")
CENT = D(".01")


def rub(x):
    return str(x.quantize(CENT))


def pct(x, denominator):
    return str((x/denominator*100).quantize(D(".0001"))) if denominator else None


def near(a,b):
    return abs(a-b) <= EPS


def groups(paper, ledger, risk):
    for source in (paper, ledger, risk):
        require_paper(source)
    at = aware(paper["observed_at"])
    if at != aware(ledger["paper_observed_at"]) or at != aware(risk["source_observed_at"]):
        raise ValueError("unmatched_snapshots")
    book = paper["book"]
    base = dec(risk["costs"]["cost_adjusted_equity"])
    equity = dec(book["equity"])
    costs = [dec(risk["costs"][x]) for x in ("additional_exchange","additional_broker")]
    if base <= 0 or equity <= 0 or min(costs)<0 or base != equity-sum(costs):
        raise ValueError("invalid_equity_and_cost")
    positions = {}
    seen_issuers = set()
    for row in ledger["rows"]:
        issuer = row["issuer"]
        if not isinstance(issuer,str) or not issuer or issuer in seen_issuers:
            raise ValueError("duplicated_or_missing_issuer")
        seen_issuers.add(issuer)
        cluster = row.get("route_candidate") or "unknown"
        if not isinstance(cluster,str) or not cluster:
            raise ValueError("invalid_research_group")
        subtotal = D(0)
        if not isinstance(row["tickers"],list) or not row["tickers"]:
            raise ValueError("missing_tickers")
        for t in row["tickers"]:
            if t in positions:
                raise ValueError("duplicate_ticker")
            p = book["positions"][t]
            q, price = dec(p["qty"]), dec(p["mark"])
            if p.get("issuer") != issuer or q==0 or price<=0 or q!=q.to_integral_value():
                raise ValueError("identity_or_mark")
            sign = 1 if q>0 else -1
            v=abs(q)*price
            subtotal+=v
            positions[t]=(issuer, cluster, sign, v)
        if not near(subtotal,dec(row["gross_mark_rub"])):
            raise ValueError("unmatched_issuer_gross")
    if set(positions)!=set(book["positions"]):
        raise ValueError("incomplete_ledger")
    if dec(book["cash"])+sum((sgn*v for _,_,sgn,v in positions.values()),D(0))!=equity:
        raise ValueError("unreconciled_equity")
    stale=sorted(set(book.get("stale_marks",[])) |
                 {t for t,p in book["positions"].items() if p.get("mark_fresh") is not True})
    return positions, base, stale


def distribute(weights, amount, limits):
    # Proportional water-filling under nonnegative capacities.
    if not weights or amount<=0 or any(v<=0 for v in weights.values()):
        raise ValueError("invalid_allocation")
    if set(weights)!=set(limits) or any(x<0 for x in limits.values()) or sum(limits.values())+EPS<amount:
        raise ValueError("infeasible_caps")
    remain=amount
    active=dict(weights)
    out={}
    while active:
        total=sum(active.values())
        over=[k for k,v in active.items() if remain*v/total > limits[k]+EPS]
        if over:
            for k in sorted(over):
                out[k]=limits[k]
                remain-=out[k]
                del active[k]
        else:
            keys=sorted(active)
            for k in keys[:-1]:
                out[k]=remain*active[k]/total
            out[keys[-1]]=remain-sum(out[k] for k in keys[:-1])
            break
    if not near(sum(out.values()),amount) or any(v<=0 or v>limits[k]+EPS for k,v in out.items()):
        raise ValueError("infeasible_caps")
    return out


def allocate(positions, mode):
    output={}
    for sign, issuer_cap in ((1,D(".12")),(-1,D(".25"))):
        sleeve={t:v for t,(_,_,sgn,v) in positions.items() if sgn==sign}
        if not sleeve: continue
        total=sum(sleeve.values())
        by_issuer=defaultdict(dict)
        group_issuers=defaultdict(set)
        for t,v in sleeve.items():
            i,c,_,_=positions[t]
            by_issuer[i][t]=v
            group_issuers[c].add(i)
        iw={i:sum(ts.values()) for i,ts in by_issuer.items()}
        if mode=="equal_issuer":
            issuer_targets=distribute({i:D(1) for i in iw},total,{i:total for i in iw})
        elif mode in ("equal_group","capped"):
            if mode=="capped" and "unknown" in group_issuers:
                raise ValueError("unclassified_research_group")
            cw={c:sum(iw[i] for i in ids) for c,ids in group_issuers.items()}
            if mode=="equal_group":
                ct=distribute({c:D(1) for c in cw},total,{c:total for c in cw})
            else:
                ct=distribute(cw,total,{c:min(total*D(".35"),total*issuer_cap*len(group_issuers[c])) for c in cw})
            issuer_targets={}
            for c,ids in group_issuers.items():
                weights={i:(D(1) if mode=="equal_group" else iw[i]) for i in ids}
                limits={i:(ct[c] if mode=="equal_group" else total*issuer_cap) for i in ids}
                issuer_targets.update(distribute(weights,ct[c],limits))
        else:
            raise ValueError("unknown_weight_rule")
        for i,ts in by_issuer.items():
            for t,target in distribute(ts,issuer_targets[i],{t:issuer_targets[i] for t in ts}).items():
                output[t]=target
        if not near(sum(output[t] for t in sleeve),total):
            raise ValueError("sleeve_not_preserved")
    if set(output)!=set(positions):
        raise ValueError("holdings_changed")
    return output


def summary(positions, amounts, base):
    gross=sum(amounts.values(),D(0))
    long=sum((amounts[t] for t,p in positions.items() if p[2]>0),D(0))
    short=gross-long
    issuer,issuer_net,cluster,cluster_net=(defaultdict(lambda:D(0)) for _ in range(4))
    for t,(i,c,sign,_) in positions.items():
        issuer[i]+=amounts[t]
        issuer_net[i]+=sign*amounts[t]
        cluster[c]+=amounts[t]
        cluster_net[c]+=sign*amounts[t]
    def metrics(exposures):
        hhi=sum(((v/gross)**2 for v in exposures.values()),D(0)) if gross else D(0)
        ranked=sorted(exposures.items(),key=lambda kv:(-kv[1],kv[0]))
        return dict(count=len(exposures),hhi=str(hhi.quantize(D(".000001"))),
                    effective_count=str((1/hhi).quantize(D(".01"))) if hhi else None,
                    max_weight_pct=pct(ranked[0][1],gross) if ranked else None,
                    top3_weight_pct=pct(sum(v for _,v in ranked[:3]),gross),
                    rows=[dict(name=k,gross_rub=rub(v),gross_weight_pct=pct(v,gross)) for k,v in ranked])
    def scenario(delta):
        return dict(delta_rub=rub(delta),delta_pct_of_baseline_nav=pct(delta,base))
    loss_by_group={c: -abs(v)*D(".20") for c,v in cluster_net.items()}
    worst=min(loss_by_group.items(),key=lambda x:(x[1],x[0])) if loss_by_group else (None,D(0))
    biggest=max((abs(x) for x in issuer_net.values()),default=D(0))
    return dict(gross_rub=rub(gross),long_rub=rub(long),short_rub=rub(short),
                net_rub=rub(long-short),issuer=metrics(issuer),research_group=metrics(cluster),
                unknown_group_gross_rub=rub(cluster.get("unknown",D(0))),
                market_uniform_20pct_down=scenario(-(long-short)*D(".20")),
                long_short_adverse_20pct=scenario(-gross*D(".20")),
                worst_single_issuer_symmetric_shock=scenario(-biggest*D(".20")),
                worst_single_group_symmetric_shock=dict(group=worst[0],**scenario(worst[1])),
                group_net_rows=[dict(name=k,net_rub=rub(v)) for k,v in sorted(cluster_net.items())])


def turnover(positions, original, new, risk):
    # Mid-model-mark notional sensitivity. No executable quantities are reported.
    sells, buys = [], []
    for t,(_,_,sign,_) in positions.items():
        d=sign*(new[t]-original[t])
        if d > EPS: buys.append(d)
        elif d < -EPS: sells.append(-d)
    sell=sum(sells,D(0)); buy=sum(buys,D(0))
    if not near(sell,buy): raise ValueError("nonzero_net_cash")
    costs=risk["costs"]
    if dec(costs["sell_broker_pct"])!=D(".28") or dec(costs["buy_broker_pct"])!=0 or dec(costs["exchange_taker_pct_each_side"])!=D(".03"):
        estimate=None
    else:
        def ceil(value, rate, floor=D(0)):
            return max(floor,(value*rate).quantize(CENT,rounding=ROUND_CEILING))
        exchange=sum((ceil(v,D(".0001725"),CENT)+ceil(v,D(".0001275"),CENT) for v in sells+buys),D(0))
        broker=sum((ceil(v,D(".0028")) for v in sells),D(0))
        estimate=dict(broker_rub=rub(broker),exchange_rub=rub(exchange),total_rub=rub(broker+exchange),
                      source=costs.get("tariff_source"),exchange_source=costs.get("exchange_source"))
    return dict(two_way_turnover_rub=rub(sell+buy),one_way_rub=rub(buy),affected_instrument_count=len(sells)+len(buys),
                estimate_if_modeled_once=estimate,mark_based_fractional_only=True,
                spread_slippage_borrow_and_tax_excluded=True)


def correlation(packet, positions, structures, base, observed):
    """Optional exact-session adjusted price panel. Metadata verification is structural,
    not an independent confirmation of adjustment/source rights. No imputed prices."""
    missing=["all_held_symbols_same_dates_no_forward_fill","at_least_61_closed_daily_observations",
             "positive_split_and_distribution_adjusted_RUB_prices",
             "source_url_and_sha256_per_symbol","explicit_session_calendar_and_source_cutoff"]
    if packet is None:
        return dict(status="blocked_no_price_panel", requirements=missing, correlation_matrix=None,
                    volatility=None)
    try:
        require_paper(packet)
        if aware(packet["paper_observed_at"])!=observed or packet["frequency"]!="D1" or packet["price_basis"]!="total_return_adjusted_RUB":
            raise ValueError("panel_metadata")
        sessions=packet["sessions"]
        parsed=[date.fromisoformat(x) for x in sessions]
        if len(parsed)<61 or len(parsed)>750 or parsed!=sorted(set(parsed)):
            raise ValueError("session_count_or_order")
        # No current-day bar without time/close proof; use latest previous Moscow day at most.
        cutoff=observed.astimezone(timezone(timedelta(hours=3))).date()
        if parsed[-1]>=cutoff or (cutoff-parsed[-1]).days>10:
            raise ValueError("future_or_stale_session")
        if not str(packet.get("session_calendar_source","")).startswith("https://"):
            raise ValueError("missing_calendar_source")
        tickers=sorted(positions)
        if set(packet["series"])!=set(tickers):
            raise ValueError("missing_or_extra_symbols")
        returns=[]
        for t in tickers:
            series=packet["series"][t]
            if series["symbol"]!=t+"@MISX" or not str(series.get("source_url","")).startswith("https://"):
                raise ValueError("source_or_identity")
            if not re.fullmatch(r"[a-f0-9]{64}",series.get("source_sha256","")) or series["source_sha256"]=="0"*64:
                raise ValueError("source_sha256")
            # Verify canonical data digest binds exactly the received sessions and price rows.
            prices=series["prices"]
            digest=hashlib.sha256(json.dumps({"sessions":sessions,"prices":prices},separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
            if series["panel_sha256"]!=digest or len(prices)!=len(parsed):
                raise ValueError("panel_digest_or_missing_prices")
            vals=[dec(x) for x in prices]
            if any(x<=0 for x in vals): raise ValueError("invalid_price")
            rs=[float(y/x-1) for x,y in zip(vals,vals[1:])]
            if any(not isfinite(x) for x in rs):raise ValueError("invalid_return")
            returns.append(rs)
        centered=[[x-sum(r)/len(r) for x in r] for r in returns]
        cov=[[sum(a*b for a,b in zip(x,y))/(len(x)-1) for y in centered] for x in centered]
        if any(not isfinite(x) for row in cov for x in row) or any(cov[i][i]<=0 for i in range(len(tickers))):
            raise ValueError("constant_or_nonfinite_series")
        corr=[[cov[i][j]/sqrt(cov[i][i]*cov[j][j]) for j in range(len(tickers))] for i in range(len(tickers))]
        if any(not isfinite(x) or abs(x)>1.00000001 for row in corr for x in row):
            raise ValueError("invalid_correlation")
        volatility={}
        for name, amounts in structures.items():
            w=[float(positions[t][2]*amounts[t]/base) for t in tickers]
            var=sum(w[i]*w[j]*cov[i][j] for i in range(len(w)) for j in range(len(w)))
            if var < -1e-12 or not isfinite(var): raise ValueError("invalid_variance")
            volatility[name]={"sample_daily_pct":round(sqrt(max(0,var))*100,6),
                              "sample_annualized_sqrt252_pct":round(sqrt(max(0,var)*252)*100,6)}
        return dict(status="conditional_sample_only", tickers=tickers, return_observations=len(parsed)-1,
                    first_session=sessions[0],last_session=sessions[-1],correlation_matrix=[[round(x,6) for x in row] for row in corr],
                    volatility=volatility, limitations=["input_panel_digest_verified", "external_source_and_adjustment_claim_not_independently_retrieved",
                                                       "sample_covariance_nonpredictive", "no_imputation", "constant_mark_weights"])
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,OverflowError) as err:
        return dict(status="blocked_invalid_price_panel",reason=str(err) if isinstance(err,ValueError) else type(err).__name__,
                    requirements=missing,correlation_matrix=None,volatility=None)


def audit(paper,ledger,risk,packet=None):
    positions,base,stale=groups(paper,ledger,risk)
    original={t:p[3] for t,p in positions.items()}
    original_summary=summary(positions,original,base)
    models={"current":original_summary}
    structures={"current":original}
    for mode in ("equal_issuer","equal_group","capped"):
        try:
            if not positions: raise ValueError("empty_portfolio")
            amounts=allocate(positions,mode)
            structures[mode]=amounts
            models[mode]=dict(status="hypothetical_fractional_structure",**summary(positions,amounts,base),
                              transition=turnover(positions,original,amounts,risk))
        except ValueError as err:
            models[mode]=dict(status="blocked",reason=str(err))
    models["capped"]["thresholds"]={"issuer_pct_of_LONG_gross":12,"issuer_pct_of_SHORT_gross":25,
                                   "research_group_pct_of_each_direction_gross":35}
    return dict(research_only=True,trading_enabled=False,source_observed_at=paper["observed_at"],
                status="indicative_stale_marks" if stale or paper["book"].get("valuation_complete") is not True else "marked_snapshot",
                position_count=len(positions),stale_tickers=stale,baseline_cost_adjusted_equity_rub=rub(base),
                structures=models,correlation=correlation(packet,positions,structures,base,aware(paper["observed_at"])),
                limitations=["same_held_universe_and_direction_gross", "no_target_quantity_price_or_trade_instructions",
                "research_route_not_verified_industry_classification", "no_optimization_or_expected_return_claim",
                "fractional_hypotheses_not_executable", "same_market_shocks_unchanged_under_fixed_signed_sleeves",
                "concentration_measures_not_probability_or_risk_bound",
                "single_issuer_and_group_shocks_apply_uniform_price_move_of_either_sign_within_group"])


def run(root, ledger_path=None, history_path=None, output=None):
    paths={"paper":root/"experimental-paper.json","risk":root/"portfolio-risk-cost.json",
           "ledger":ledger_path or root/"held-evidence-ledger-reviewed.json"}
    if history_path is not None: paths["history"]=history_path
    raw={k:p.read_bytes() for k,p in paths.items()}
    parsed={k:json.loads(v) for k,v in raw.items()}
    report=audit(parsed["paper"],parsed["ledger"],parsed["risk"],parsed.get("history"))
    report["input_sha256"]={k:hashlib.sha256(v).hexdigest() for k,v in raw.items()}
    target=output or root/"portfolio-structure.json"
    if target.resolve() in {p.resolve() for p in paths.values()}:
        raise ValueError("cannot_overwrite_input")
    target.write_text(json.dumps(report,ensure_ascii=False,allow_nan=False,indent=2))
    print("STRUCTURE",report["status"],report["position_count"],"stale",len(report["stale_tickers"]))
    for k,v in report["structures"].items():
        if v.get("status")=="blocked":print(k,v);continue
        print(k,"issuer_max",v["issuer"]["max_weight_pct"],"group_max",v["research_group"]["max_weight_pct"],
              "largest_issuer_shock",v["worst_single_issuer_symmetric_shock"]["delta_rub"],"group_shock",v["worst_single_group_symmetric_shock"]["delta_rub"],
              "transition",v.get("transition"))
    print("CORRELATION",report["correlation"]["status"])
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=Path("."))
    p.add_argument("--ledger",type=Path)
    p.add_argument("--history",type=Path)
    p.add_argument("--output",type=Path)
    a=p.parse_args()
    run(a.root,a.ledger,a.history,a.output)
