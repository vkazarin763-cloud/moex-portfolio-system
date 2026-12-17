"""Frozen roll-aware cross-instrument SBERF futures validation. Research only."""
from __future__ import annotations
import argparse, json, math, statistics
from pathlib import Path
from research.autonomous_agent.strategy_batch import build_hypothesis_signals
from research.carver_moex.roll_audit import audit_roll_calendar
from research.carver_moex.strategy_backtest_quarterly import build_causal_series

SBERF_POINT_VALUE_RUB=1.0
SBERF_TICK_VALUE_RUB=1.0
FINAM_FUTURES_SELL_RATE=0.0008
REFERENCE_CAPITAL_RUB=50000.0
CANDIDATES=("sma_slope_20","price_sma_50","macd_12_26","trend_20","vol_scaled_mom_20")
TICK_SCENARIOS=(0.5,1.0,2.0,4.0)
ROLL_BUFFER_SCENARIOS=(5,7,10)

def _sell_fee(price, units):
    return float(price)*SBERF_POINT_VALUE_RUB*units*FINAM_FUTURES_SELL_RATE

def _execution_cost(old_position,new_position,row,indexes,day,ticks_per_side):
    if row["is_roll_date"]:
        roll=row["roll"]; outgoing=roll["outgoing_secid"]; incoming=roll["incoming_secid"]
        old=float(indexes[outgoing][day]["close"]); new=float(indexes[incoming][day]["close"])
        orders=abs(old_position)+abs(new_position)
        commission=_sell_fee(old,max(old_position,0))+_sell_fee(new,max(-new_position,0))
    else:
        secid=row["contract_during_day"]; close=float(indexes[secid][day]["close"])
        orders=abs(new_position-old_position)
        commission=_sell_fee(close,max(old_position-new_position,0))
    return commission,orders*ticks_per_side*SBERF_TICK_VALUE_RUB,orders

def _trade_gross_pnls(series,signal,start):
    rows,dates,indexes=series["rows"],series["dates"],series["indexes"]
    trades=[]; side=0; pnl=0.0
    for i in range(start,len(rows)-1):
        new_side=signal[i]
        if side and new_side!=side:
            trades.append(pnl); pnl=0.0; side=0
        if new_side:
            if not side: side=new_side
            contract=rows[i]["active_after_close"]
            pnl+=new_side*(float(indexes[contract][dates[i+1]]["close"])-float(indexes[contract][dates[i]]["close"]))*SBERF_POINT_VALUE_RUB
    if side: trades.append(pnl)
    return trades

def _simulate(series,signal,ticks,start):
    rows,dates,indexes=series["rows"],series["dates"],series["indexes"]
    old=signal[start-1] if start else 0
    gross=[]; commissions=[]; tick_costs=[]; net=[]; equity=[0.0]; roll_events=orders_total=0
    for i in range(start,len(rows)-1):
        day,next_day,row=dates[i],dates[i+1],rows[i]; new=signal[i]
        fee,tick,orders=_execution_cost(old,new,row,indexes,day,ticks)
        contract=row["active_after_close"]
        pnl=new*(float(indexes[contract][next_day]["close"])-float(indexes[contract][day]["close"]))*SBERF_POINT_VALUE_RUB
        value=pnl-fee-tick
        gross.append(pnl); commissions.append(fee); tick_costs.append(tick); net.append(value); equity.append(equity[-1]+value)
        orders_total+=orders
        if row["is_roll_date"] and orders: roll_events+=1
        old=new
    final=rows[-1]; day=dates[-1]; contract=final["active_after_close"]
    pos=old; close=float(indexes[contract][day]["close"]); final_orders=abs(pos)
    final_fee=_sell_fee(close,max(pos,0)); final_tick=final_orders*ticks*SBERF_TICK_VALUE_RUB
    if net:
        commissions[-1]+=final_fee; tick_costs[-1]+=final_tick; net[-1]-=final_fee+final_tick; equity[-1]-=final_fee+final_tick
    orders_total+=final_orders
    peak=dd=0.0
    for v in equity: peak=max(peak,v); dd=max(dd,peak-v)
    std=statistics.stdev(net) if len(net)>1 else 0.0
    mean=statistics.mean(net) if net else 0.0
    trades=_trade_gross_pnls(series,signal,start); gross_profit=sum(x for x in trades if x>0)
    largest=max(trades,default=0.0); total=sum(net); years=len(net)/252
    return {
      "gross_pnl_rub_per_contract":round(sum(gross),2),
      "estimated_finam_sell_commission_rub_per_contract":round(sum(commissions),2),
      "estimated_tick_cost_rub_per_contract":round(sum(tick_costs),2),
      "estimated_total_cost_rub_per_contract":round(sum(commissions)+sum(tick_costs),2),
      "net_pnl_rub_per_contract":round(total,2),
      "net_pnl_pct_of_50000_reference_capital":round(total/REFERENCE_CAPITAL_RUB*100,2),
      "simple_annualized_net_return_pct_of_reference_capital":round(total/REFERENCE_CAPITAL_RUB/years*100,2) if years else 0.0,
      "max_drawdown_rub_per_contract":round(dd,2),
      "max_drawdown_pct_of_reference_capital":round(dd/REFERENCE_CAPITAL_RUB*100,2),
      "annualized_daily_sharpe":round(mean/std*math.sqrt(252),3) if std else 0.0,
      "active_days":sum(x!=0 for x in signal[start:]),"trade_count":len(trades),
      "largest_gross_trade_pct_of_total_gross_profit":round(largest/gross_profit*100,2) if gross_profit>0 else None,
      "net_pnl_after_removing_largest_gross_trade_approx_rub":round(total-largest,2),
      "execution_count_including_rolls_and_final_exit":orders_total,"roll_events_with_open_position":roll_events,
      "trading_days":len(net),"sample_from":dates[start+1].isoformat(),"sample_to":dates[-1].isoformat(),
      "account_feasibility":"unknown_historical_margin_and_reserve_not_in_dataset"}

def run_sberf_validation(payload):
    contracts=payload.get("contracts",[]); bars=payload.get("daily_bars",{})
    if len(contracts)<2 or not bars: raise ValueError("SBERF payload requires explicit contracts and daily_bars")
    if any(not c.get("secid") or not c.get("expiry_date") for c in contracts): raise ValueError("every expiry needs explicit security ID and expiry date")
    results=[]; roll_summaries=[]
    for buffer in ROLL_BUFFER_SCENARIOS:
        audit=audit_roll_calendar(payload,expiry_buffer_days=buffer)
        series=build_causal_series(payload,audit)
        if len(series["rows"])<200: raise ValueError("at least 200 stitched SBERF sessions are required")
        signals=build_hypothesis_signals(series["rows"]); oos=max(61,int(len(series["rows"])*0.60)); start=max(0,oos-1)
        roll_summaries.append({"expiry_buffer_calendar_days":buffer,"rolls":[{
          "outgoing":p["outgoing_secid"],"incoming":p["incoming_secid"],"roll_date":p["proposed_roll_date"],
          "overlap_sessions":p["overlap_sessions"],"roll_rule":p["roll_rule"],
          "same_day_contract_price_gap_points":round(p["same_day_price_gap"]["absolute"],2) if p.get("same_day_price_gap") else None
        } for p in audit["roll_pairs"]]})
        for name in CANDIDATES:
            for ticks in TICK_SCENARIOS:
                results.append({"expiry_buffer_calendar_days":buffer,"strategy":name,"sample":"last_40pct_out_of_sample","ticks_per_side":ticks,**_simulate(series,signals[name],ticks,start)})
    return {
      "schema_version":1,"status":"research_only_cross_instrument_replication","instrument":"SBERF / Sberbank ordinary-share futures",
      "period":{"from":series["first_date"],"to":series["last_date"]},"bars":len(series["rows"]),
      "candidate_policy":"frozen from prior Si screen; no SBERF parameter tuning","candidates":list(CANDIDATES),
      "reference_account_scenario":{"starting_capital_rub":50000,"position_assumption":"one SBRF futures contract; no compounding or fractional contracts",
        "return_denominator":"50,000 RUB starting capital","account_return_warning":"per-contract P/L divided by 50,000 is illustrative, not a backtested account return; delivery is not modeled",
        "historical_margin_and_reserve":"unknown; affordability not established"},
      "contract_specification":{"contract_size_shares":100,"price_quotation":"SBRF contract points (1 point = RUB 1 per contract)","price_tick_points":1,
        "tick_value_rub":1,"point_value_rub":1,"broker_sell_commission_rate":0.0008,"broker_buy_commission_rate":0.0,
        "sources":["https://www.moex.com/en/derivatives/futures-on-shares/srz6","https://broker.finam.ru/landing/tariff-learn-more/"],
        "effective_date_caveat":"tick and fee parameters require validation for every historical expiry"},
      "cost_model":{"tick_cost_scenarios_per_execution_side":list(TICK_SCENARIOS),
        "broker_commission":"Finam published futures sell rate 0.08%; buy 0%; applied to SBERF point quotation times 1 RUB per point",
        "exchange_fees":"not included; historical per-contract exchange fee schedule not verified",
        "roll_execution":"outgoing and incoming contract legs charged on audited roll date",
        "spread_slippage":"tick scenarios are proxies, not observed bid/ask fills"},
      "roll_buffer_scenarios":roll_summaries,"results":results,
      "limitations":["Daily OHLCV does not provide executable bid/ask or market impact.",
        "Historical exchange fee and margin schedules are not included.",
        "SBRF contract size, quote scale and tick parameters require effective-date validation across historical expiries.",
        "Roll dates use audited expiry-buffer rule when no eligible volume crossover is observed.",
        "Signals use causal adjusted closes; P/L uses actual held-contract closes.",
        "Per-contract P/L divided by 50,000 is not true account return or proof of affordability.",
        "SBRF is deliverable; this simulation closes positions before expiry and does not model physical delivery.",
        "Candidates were selected from Si results, so this is not fully independent validation."]}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--input",default="carver-sberf-2024-2027-raw.json")
    parser.add_argument("--output",default="sberf-cross-instrument-validation.json")
    args=parser.parse_args()
    payload=json.loads(Path(args.input).read_text(encoding="utf-8"))
    report=run_sberf_validation(payload)
    Path(args.output).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"instrument":report["instrument"],"period":report["period"],"bars":report["bars"],"results":len(report["results"]),"output":args.output},ensure_ascii=False))
    return 0
if __name__=="__main__": raise SystemExit(main())
