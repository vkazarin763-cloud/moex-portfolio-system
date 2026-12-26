"""Deterministic long-only allocation and hypothetical next-observation accounting."""
import statistics
from decimal import Decimal as D

from portfolio_engine.portfolio_manager import construct_target

START = 10_000_000
LIMITS = dict(names=10, single_pct=10, defensive_pct=5, minimum_cash_pct=5,
              max_positive_correlation=.85, common_returns=30, max_plan_age_s=300)


def correlations(assets, now, stamp):
    histories = {}
    for symbol, asset in assets.items():
        history = asset.get("history")
        if not history or history.get("source") != asset["quote"]["source"]:
            continue
        closes = history["closes"]
        if history["unit"] != "kopeck/share" or stamp(history["received"]) > now:
            continue
        dates = sorted(closes)
        if len(dates) < 31 or any(type(v) is not int or v <= 0 for v in closes.values()):
            continue
        dates = dates[-31:]
        times = [stamp(t) for t in dates]
        if (times != sorted(set(times)) or times[-1] > stamp(history["received"])
                or (now-times[-1]).days > 7 or len({t.date() for t in times}) != 31):
            continue
        histories[symbol] = (dates, [closes[b]/closes[a]-1 for a,b in zip(dates, dates[1:])])
    result = {}
    for a, (dates, x) in histories.items():
        for b, (other, y) in histories.items():
            if a < b and dates == other and min(x) != max(x) and min(y) != max(y):
                result[a+"-"+b] = statistics.correlation(x, y)
    return result or None


def allocate(ideas, now, corr):
    ranked = sorted(ideas, key=lambda a: (-a.score, -a.confidence, -a.data_quality, a.instrument))
    chosen, rejected = [], {}
    for idea in ranked:
        symbol = idea.instrument
        if not idea.eligible(now) or not idea.score:
            rejected[symbol] = "quality_gate"
        elif len(chosen) >= LIMITS["names"]:
            rejected[symbol] = "name_limit"
        elif any((corr or {}).get("-".join(sorted((symbol, x.instrument))), -1)
                 > LIMITS["max_positive_correlation"] for x in chosen):
            rejected[symbol] = "correlation_limit"
        else:
            chosen.append(idea)
    target = construct_target(chosen, now, max_positions=LIMITS["names"])
    return {p.instrument: p.weight for p in target.positions}, rejected


def fee(amount, rate):
    return (amount * rate + 9999) // 10000


def simulate(model, old, assets, weights, previous, now, rates, stress, stamp):
    cash, qty, peak, worst, volume = old
    qty = qty.copy()
    quotes = {k: a["quote"] for k,a in assets.items()}
    buys, sells = rates
    fills = {}
    planned = {}
    if previous and previous["status"] == "planned":
        when = stamp(previous["at"])
        if (now-when).total_seconds() <= LIMITS["max_plan_age_s"]:
            planned = previous["targets"]
    # Sell first. Never use unfilled proceeds. Preserve the previous rank for buys.
    for k in sorted(planned, key=lambda k: planned[k] >= qty.get(k, 0)):
        q = quotes[k]
        change = planned[k] - qty.get(k, 0)
        if not change or stamp(q["at"]) <= when:
            continue
        buy = change > 0
        price = q["ask" if buy else "bid"]
        lot = q["lot"]
        count = min(abs(change)//lot, q["depth_lots"])
        rate = buys if buy else sells
        if buy:
            nav = cash + sum(n*quotes[x]["bid"] for x,n in qty.items())
            available = max(0, cash - (nav+19)//20)
            affordable = available*10000//(10000+rate)
            cap = nav//(20 if model == "defensive" else 10)
            room = max(0, cap - qty.get(k, 0)*price)
            count = min(count, min(room, affordable)//(lot*price))
        delta = count*lot*(1 if buy else -1)
        cost = fee(abs(delta)*price, rate)
        cash -= delta*price + cost
        qty[k] = qty.get(k, 0) + delta
        volume += abs(delta)*price
        fills[k] = dict(shares=delta, fee_kop=cost, unfilled=change-delta)
    gross = {k: n*quotes[k]["bid"] for k,n in qty.items()}
    equity = cash + sum(v-fee(v, sells) for v in gross.values())
    peak = max(peak, equity)
    worst = max(worst, 1-equity/peak)
    factor = D(".5") if model == "defensive" else D(1)
    if stress and model != "control":
        factor = D(0)
    targets = {}
    for k in dict.fromkeys([*weights, *assets]):
        q = quotes[k]
        budget = int(equity*weights.get(k, 0)*factor)
        targets[k] = budget//(q["lot"]*q["ask"])*q["lot"]
    row = dict(status="planned", reason="stress_cash" if not factor else "ranked_long",
               at=now.isoformat(), targets=targets, simulated_fills=fills,
               shares=qty, cash_rub=cash/100, net_pnl_rub=(equity-START)/100,
               max_drawdown=worst, turnover=volume/START,
               max_weight=max(gross.values(), default=0)/equity if equity else None,
               shock_minus30_rub=-sum(gross.values())*.003)
    sectors = {}
    unknown = 0
    for k, value in gross.items():
        sector = assets[k].get("sector")
        if isinstance(sector, str) and sector:
            sectors[sector] = sectors.get(sector, 0) + value
        else:
            unknown += value
    total = sum(gross.values())
    row["risk_cost"] = dict(gross_kop=total, net_kop=total, mark="bid",
        gross_ratio=total/equity if equity else None, unknown_sector_kop=unknown,
        max_sector_ratio=max(sectors.values(), default=0)/equity if equity and not unknown else None,
        sector_breach=any(v*4 > equity for v in sectors.values()) if not unknown else None,
        paid_fee_kop=sum(f["fee_kop"] for f in fills.values()),
        close_fee_kop=sum(fee(v,sells) for v in gross.values()),
        unfilled_shares=sum(abs(f["unfilled"]) for f in fills.values()),
        slippage_kop=None, short="locked", financing="cash_only",
        adverse_20_kop=-total/5)
    if len(assets) == 1:
        k = next(iter(assets))
        row.update(target_shares=targets[k], simulated_delta=fills.get(k, {}).get("shares", 0))
    return row, [cash, qty, peak, worst, volume]
