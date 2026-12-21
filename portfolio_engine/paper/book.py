"""Atomic virtual NAV cycle. Cash and price fields serialized as decimal strings."""
from copy import deepcopy
from datetime import datetime
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR

from ..execution.guardrails import deterministic_intent_id, validate_intent, OrderIntent, ExecutionConfig
from .market import eligible, fresh
from .strategy import plan, metric, require


def initial(capital):
    require(capital.is_finite() and capital > 0, "capital")
    return dict(initial=str(capital), cash=str(capital), peak=str(capital), positions={}, fills=[],
                dividends={}, gross_realized="0", broker="0", exchange="0", borrow="0",
                slippage="0", turnover="0", max_drawdown="0", base={}, last=None)


def add(book, field, delta):
    book[field] = str(D(book[field])+delta)


def fill(b, t, delta, q, row, costs, now):
    lot = q["lot"]
    capacity = row["available_qty"]
    require(type(capacity) is int and capacity >= 0 and delta % lot == 0, "lot_or_depth")
    size = min(abs(delta), capacity)//lot*lot
    if not size:
        return
    sign = 1 if delta > 0 else -1
    ref = metric(q, "ask" if sign > 0 else "bid")
    tick = metric(q, "tick")
    raw = ref*(1+sign*metric(costs, "slip_bps")/10000)
    price = tick*(raw/tick).to_integral_value(rounding=ROUND_CEILING if sign > 0 else ROUND_FLOOR)
    value = size*price
    side = "BUY" if sign > 0 else "SELL"
    intent = OrderIntent(t, side, size, lot, value, datetime.fromisoformat(q["at"]),
                         True, True, True, q["open"])
    reasons = validate_intent(intent, ExecutionConfig(minimum_lot_only=False,
                              max_order_notional=D(b["initial"])), now, 120)
    require(reasons == ("live_trading_disabled",), "paper_intent")
    key = deterministic_intent_id("paper", q["at"], t, side, abs(delta))
    require(not any(f["ticker"] == t and f["quote"] == q["at"] for f in b["fills"]), "duplicate_quote")
    p = b["positions"].setdefault(t, dict(qty=0, avg="0", sector=row["sector"], issuer=row["issuer_key"]))
    old, avg = p["qty"], D(p["avg"])
    new = old + sign*size
    require(old*new >= 0, "close_before_flip")
    if old*sign < 0:
        add(b, "gross_realized", (avg-price)*size*sign)
    else:
        p["avg"] = str((avg*abs(old)+value)/abs(new))
    p["qty"] = new
    if not new:
        del b["positions"][t]
    add(b, "turnover", value)
    add(b, "slippage", abs(price-ref)*size)
    add(b, "cash", -sign*value)
    for k in ("broker", "exchange"):
        fee = (value*metric(costs, k+"_bps")/10000).quantize(D(".01"), rounding=ROUND_CEILING)
        add(b, k, fee)
        add(b, "cash", -fee)
    require(D(b["cash"]) >= 0, "insufficient_cash")
    b["fills"].append(dict(id=key, ticker=t, at=now.isoformat(), quote=q["at"], price=str(price),
                           qty=size*sign, cancelled_remainder=abs(delta)-size))


def nav(b, marks):
    return D(b["cash"])+sum(p["qty"]*marks[t] for t,p in b["positions"].items())


def cycle(previous, market, inputs, news, now, rebalance=False):
    b = deepcopy(previous)
    if b["last"]:
        require(datetime.fromisoformat(b["last"]) < now, "out_of_order")
    from ..cashflows.feed import reviewed_rows
    quotes, rows = market["quotes"], reviewed_rows(inputs, now)
    targets, neutral, decisions = plan(quotes, rows, news, now)
    marks = {t:(metric(q,"bid")+metric(q,"ask"))/2 for t,q in quotes.items() if eligible(q, now)}
    for t,p in b["positions"].items():
        require(t in marks, "unpriced_position")
        require(t in rows and rows[t]["events_clear"] is True and fresh(rows[t]["events_at"], now, 86400),
                "corporate_review")
        if p["qty"] < 0:
            rate = metric(rows[t], "borrow_apr")
            require(fresh(rows[t]["borrow_at"], now, 900) and 0 <= rate <= 1, "borrow_gap")
            elapsed = D(str((now-datetime.fromisoformat(b["last"])).total_seconds()))
            charge = -p["qty"]*marks[t]*rate*elapsed/(365*86400)
            add(b, "borrow", charge)
            add(b, "cash", -charge)
    for event in inputs.get("dividends", []):
        key = event["id"]
        record, paid = [datetime.fromisoformat(event[k]) for k in ("entitlement_at","paid_at")]
        require(key and event["verified"] is True and record <= paid and metric(event, "per_share") >= 0,
                "dividend_evidence")
        if paid > now:
            continue
        entitled = sum(f["qty"] for f in b["fills"] if f["ticker"] == event["ticker"]
                       and datetime.fromisoformat(f["at"]) <= record)
        amount = str(entitled*metric(event, "per_share"))
        if key in b["dividends"]:
            require(b["dividends"][key] == amount, "dividend_revision")
        else:
            add(b, "cash", D(amount))
            b["dividends"][key] = amount
    equity = nav(b, marks)
    require(equity > 0, "insolvent")
    if rebalance and (targets or neutral):
        costs = inputs["costs"]
        require(all(0 <= metric(costs, k) <= 100 for k in ("broker_bps","exchange_bps","slip_bps")), "costs")
        desired = {t:0 for t in neutral}
        sectors = {}
        for a in targets:
            t = a.instrument
            sector = rows[t]["sector"]
            lot = quotes[t]["lot"]
            weight = min(a.weight, D(".25")-sectors.get(sector, D(0)))
            sectors[sector] = sectors.get(sector, D(0))+weight
            qty = int(equity*weight/marks[t]/lot)*lot
            if a.direction.value == "SHORT":
                qty = -min(qty, rows[t]["borrow_qty"]//lot*lot)
            desired[t] = qty
        changes = []
        for t,qty in desired.items():
            old = b["positions"].get(t, {}).get("qty", 0)
            if old*qty < 0:
                qty = 0
            decisions[t]["target_qty"] = qty
            if old != qty and (not old or not qty or abs(old-qty)*marks[t] >= equity*D(".01")):
                changes.append((abs(qty)>abs(old), t, qty-old))
        for increase,t,delta in sorted(changes):
            if increase:
                gross = sum(abs(p["qty"])*marks[k] for k,p in b["positions"].items())
                sector = sum(abs(p["qty"])*marks[k] for k,p in b["positions"].items()
                             if p["sector"] == rows[t]["sector"])
                if (gross+abs(delta)*marks[t] > equity*D(".95")
                    or sector+abs(delta)*marks[t] > equity*D(".25")
                    or any(k != t and p["issuer"] == rows[t]["issuer_key"] for k,p in b["positions"].items())):
                    decisions[t]["blocked"] = "concentration"
                    continue
            fill(b,t,delta,quotes[t],rows[t],costs,now)
    equity = nav(b, marks)
    require(equity > 0, "insolvent_after_costs")
    unrealized = sum((marks[t]-D(p["avg"]))*p["qty"] for t,p in b["positions"].items())
    net = D(b["gross_realized"])+sum(map(D,b["dividends"].values()))-sum(D(b[k]) for k in ("broker","exchange","borrow"))
    capital = D(b["initial"])
    require(abs(equity-capital-net-unrealized) < D(".0001"), "reconciliation")
    b["peak"] = str(max(equity, D(b["peak"])))
    dd = equity/D(b["peak"])-1
    b["max_drawdown"] = str(min(dd, D(b["max_drawdown"])))
    comparisons = {}
    for symbol in ("IMOEX","MCFTR"):
        idx = market["indices"].get(symbol,{})
        if (fresh(idx.get("at"), now, 4*86400 if symbol == "MCFTR" else 120)
                and idx.get("price") is not None and metric(idx,"price") > 0):
            if symbol not in b["base"]:
                b["base"][symbol] = dict(price=str(idx["price"]), at=idx["at"], equity=str(equity))
            if symbol in b["base"]:
                base = b["base"][symbol]
                comparisons[symbol] = dict(start=base["at"], end=idx["at"],
                    index_return=str(metric(idx,"price")/D(base["price"])-1),
                    portfolio_since_observation=str(equity/D(base["equity"])-1),
                    synchronous=fresh(idx["at"],now))
    exposures = {t:abs(p["qty"])*marks[t]/equity for t,p in b["positions"].items()}
    sectors = {}
    for ticker, weight in exposures.items():
        sector = b["positions"][ticker]["sector"]
        sectors[sector] = sectors.get(sector, D(0))+weight
    b["risk"] = dict(gross=str(sum(exposures.values())),
                     single_breaches=sorted(t for t,v in exposures.items() if v>D(".10")),
                     sector_breaches=sorted(t for t,v in sectors.items() if v>D(".25")),
                     gross_breach=sum(exposures.values())>D(".95"))
    b.update(last=now.isoformat(), equity=str(equity), net_realized=str(net), unrealized=str(unrealized),
             drawdown=str(dd), performance=str(equity/capital-1), turnover_ratio=str(D(b["turnover"])/capital),
             benchmarks=comparisons)
    # One end-of-observation record per Moscow trading date, no invented gaps.
    from .market import MOSCOW
    day = now.astimezone(MOSCOW).date().isoformat()
    b.setdefault("history", {})[day] = dict(at=b["last"], equity=str(equity),
        turnover=b["turnover"], drawdown=b["drawdown"], indices={
            k:market["indices"][k] for k in comparisons})
    return b, decisions
