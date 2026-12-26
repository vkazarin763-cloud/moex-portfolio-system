"""Research-only relative candidate sensitivity, distinct from structural risk audit.

No portfolio/position weights are changed; no orders or share quantities.
Only artificial scenarios are currently admitted. Real packet provenance and
terminal return calibration require independent validation outside this module.
"""
import argparse
import json
from datetime import datetime
from decimal import Decimal as D
from pathlib import Path
from hashlib import sha256
from collections import defaultdict

def n(v):
    if isinstance(v,bool):
        raise ValueError("boolean_numeric")
    x=D(str(v))
    if not x.is_finite():
        raise ValueError("nonfinite")
    return x

def time(v):
    t=datetime.fromisoformat(v)
    if t.utcoffset() is None: raise ValueError("naive_time")
    return t

def fmt(v): return str(v.quantize(D(".0001")))

def inspect(packet):
    if packet.get("research_only") is not True or packet.get("trading_enabled") is not False:
        raise ValueError("research_only_required")
    report=dict(research_only=True,trading_enabled=False,execution_allowed=False,
                weight_changes=False,orders=[],comparisons=[],conditional_candidates=0,
                status="blocked",limitations=[
                    "Synthetic sensitivity only; not a calibrated return forecast or a recommendation.",
                    "Existing shorts frozen. Single independent pair comparisons, never aggregate proposals.",
                    "Money-market and maturity-matched OFZ scenario are model-only; no guaranteed yield.",
                    "Costs are model estimates, not actual tariff; exclude tax, financing and additional impact.",
                    "No candidate/held data from the private book are published."])
    if packet.get("kind") != "synthetic_fixture":
        report["blockers"]=["independent_forward_return_calibration_unverified",
                            "reviewed_terminal_case_and_quote_adapter_not_available"]
        return report
    now=time(packet["as_of"])
    horizon=packet["horizon_end"]
    if time(horizon)<=now: raise ValueError("past_horizon")
    nav=n(packet["nav"])
    if nav<=0: raise ValueError("nav")
    cfg=packet["policy"]
    budget=n(cfg["one_way_max_pct_nav"]); liquidity_fraction=n(cfg["max_fraction_daily_turnover"])
    sector_cap=n(cfg["sector_cap_pct"]); issuer_cap=n(cfg["issuer_cap_pct"])
    risk_cap=n(cfg["max_gross_pct"]); risk_margin=n(cfg["extra_hurdle_pp"])
    min_improvement=n(cfg["min_improvement_pp"])
    costs={k:n(cfg[k]) for k in ("sell_fee_pct","buy_fee_pct","exit_fee_pct","extra_slippage_pct")}
    if not (0<budget<=5 and 0<liquidity_fraction<=D(".01") and 0<issuer_cap<=sector_cap<=100
            and 0<risk_cap<=200 and 0<=risk_margin<=100 and 0<=min_improvement<=100
            and all(0<=v<=10 for v in costs.values())):
        raise ValueError("policy_bounds")
    surrogates=packet["benchmarks"]
    if set(surrogates)!={"cash","ofz"}: raise ValueError("benchmark_coverage")
    def returns(row):
        if row.get("horizon_end")!=horizon or row.get("return_basis")!="RUB_nominal_total_return_pct":
            raise ValueError("basis_or_horizon")
        if time(row["as_of"])!=now: raise ValueError("stale_scenario")
        a,b,c=map(n,row["returns"])
        if not -100<=a<=b<=c<=1000: raise ValueError("scenario_bounds")
        return a,b,c
    for b in surrogates.values(): returns(b)
    hurdle=max(returns(b)[2] for b in surrogates.values())+risk_margin
    held=packet["held"]; candidates=packet["candidates"]
    ids=[r["ticker"] for r in held+candidates]
    if len(set(ids))!=len(ids) or not held: raise ValueError("duplicate_or_empty_universe")
    sect=defaultdict(D); issuers=defaultdict(D)
    gross=D(0)
    for r in held:
        w=n(r["weight_pct_nav"]); gross+=abs(w)
        if not w or not r.get("issuer") or not r.get("sector") or r["sector"]=="unknown":
            raise ValueError("holding_identity")
        sect[r["sector"]]+=abs(w); issuers[r["issuer"]]+=abs(w)
    def quote(row):
        if row.get("quote_fresh") is not True or row.get("delayed") is not False:
            raise ValueError("stale_or_delayed")
        age=(now-time(row["quote_at"])).total_seconds()
        if not 0<=age<=120: raise ValueError("stale_or_future_quote")
        bid,ask,turnover=map(n,(row["bid"],row["ask"],row["daily_turnover_rub"]))
        if not 0<bid<=ask or turnover<=0: raise ValueError("invalid_quote")
        spread=(ask/bid-1)*100
        if spread>D(".5"): raise ValueError("wide_spread")
        return spread,turnover
    for donor in sorted(held,key=lambda x:x["ticker"]):
        for receiver in sorted(candidates,key=lambda x:x["ticker"]):
            if len(report["comparisons"])>=10000: raise ValueError("pair_limit")
            row=dict(held=donor["ticker"],candidate=receiver["ticker"],status="blocked",
                     reasons=[],not_a_trade=True)
            report["comparisons"].append(row)
            try:
                w=n(donor["weight_pct_nav"])
                if w<0: raise ValueError("short_frozen")
                if not receiver.get("issuer") or not receiver.get("sector") or receiver["sector"]=="unknown":
                    raise ValueError("candidate_unclassified")
                if gross>risk_cap: raise ValueError("gross_cap")
                if donor.get("evidence_status")!="synthetic_reviewed" or receiver.get("evidence_status")!="synthetic_reviewed":
                    raise ValueError("insufficient_evidence")
                sl,tl=quote(donor); sr,tr=quote(receiver)
                _,_,held_upper=returns(donor)
                candidate_lower,_,_=returns(receiver)
                # Full conservative round-trip cost allowance, including additional slippage.
                model_cost=sl+sr+sum(costs.values())
                net=candidate_lower-model_cost
                if net<=hurdle: raise ValueError("cash_ofz_hurdle")
                if net-held_upper<=min_improvement: raise ValueError("uncertainty_or_cost")
                a=min(budget,w/2,min(tl,tr)*liquidity_fraction/nav*100)
                if receiver["issuer"]!=donor["issuer"]:
                    a=min(a,issuer_cap-issuers[receiver["issuer"]])
                elif issuers[receiver["issuer"]]>issuer_cap: raise ValueError("issuer_cap")
                if receiver["sector"]!=donor["sector"]:
                    a=min(a,sector_cap-sect[receiver["sector"]])
                elif sect[receiver["sector"]]>sector_cap: raise ValueError("sector_cap")
                if a<=0: raise ValueError("no_capacity")
                row.update(status="synthetic_conditional_dominance",candidate_lower_net_pct=fmt(net),
                           held_upper_pct=fmt(held_upper),hurdle_pct=fmt(hurdle),
                           relative_margin_pp=fmt(net-held_upper),model_cost_pct=fmt(model_cost),
                           # Report headroom only, not suggested position/weight changes.
                           one_way_budget_ceiling_pct_nav=fmt(a))
                report["conditional_candidates"]+=1
            except (ValueError,TypeError,KeyError,ArithmeticError) as e:
                row["reasons"].append(str(e))
    report["status"]="synthetic_comparisons_only"
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    raw=a.input.read_bytes()
    try:
        result=inspect(json.loads(raw))
    except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
        result=dict(research_only=True,trading_enabled=False,execution_allowed=False,
                    weight_changes=False,orders=[],comparisons=[],conditional_candidates=0,
                    status="blocked",blockers=[type(exc).__name__])
    result["input_sha256"]=sha256(raw).hexdigest()
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
    print("CANDIDATE RELATIVE RESEARCH",result["status"],result["conditional_candidates"])

if __name__=="__main__":main()
