"""Lab/5. Only synthetic packets, signed shares and integer kopecks."""
from decimal import Decimal as D
from datetime import timedelta

from .book import START, LIMITS, fee
from .sessions import digest

YEAR = 365*86400
PUBLIC = ("MRKV","MSNG","PHOR","SELG","SVAV","UWGN")


def public_scenario():
    # Public screening only. No instrument can acquire a locate from this table.
    return dict(as_of="2026-12-27",listed=len(PUBLIC),admitted=0,verified=False,
                borrow_apr_bps=1300,broker_buy_bps=0,broker_sell_bps=28,exchange_bps=None,
                knur_short_risk_bps={"MRKV":21121},
                blockers=["account_permission","borrow_quantity_and_term","margin",
                          "exchange_fee","dividends","market"])


def integer(value,minimum=0):
    return type(value) is int and value>=minimum


def gate(s,state,now,stamp):
    if s["mode"]!="synthetic":
        return "synthetic_only"
    tariff = s["tariff"]
    if (tariff["source"]!="fixture" or not integer(tariff.get("exchange_bps"),1)
            or tariff["exchange_bps"]>100 or tariff.get("hash")!=digest(
                {k:v for k,v in tariff.items() if k not in ("verified","hash")})):
        return "exchange_fee_unknown"
    packet = s["control_inputs"]["verified"]
    if packet.get("dividends_complete") is not True or not isinstance(packet.get("dividends"),list):
        return "dividend_gap"
    events = {}
    for event in packet["dividends"]:
        key = event["id"]
        if (not isinstance(key,str) or not key or key in events or event.get("verified") is not True
                or event["ticker"] not in s["assets"] or not integer(event["per_share_kop"],1)
                or stamp(event["published"])>now
                or stamp(event["published"])>stamp(event["entitlement_at"])
                or stamp(event["entitlement_at"])>stamp(event["paid_at"])):
            return "dividend_invalid"
        events[key] = digest(event)
    for key,h in state.get("event_hashes",{}).items():
        if events.get(key)!=h:
            return "dividend_revision"
    last = state.get("signed_at")
    if last and any(e["id"] not in state["event_hashes"] and stamp(e["entitlement_at"])<=stamp(last)
                    for e in packet["dividends"]):
        return "late_dividend"
    for k,a in s["assets"].items():
        if a["assessment"]["direction"] not in ("LONG","SHORT"):
            return "direction"
        r = packet["rows"][k]
        if r.get("multiplier")!=1 or r.get("events_clear") is not True or r.get("tradable") is not True:
            return "corporate_or_market_gap"
        old = state.get("loans",{}).get(k)
        if a["assessment"]["direction"]!="SHORT" and not old and "loan" not in r:
            continue
        term = r.get("loan",{})
        if (term.get("symbol")!=k or term.get("isin")!=r["isin"] or term.get("source")!="fixture"
                or term.get("verified") is not True or term.get("day_count")!="ACT/365"
                or term.get("dividends_complete") is not True or term.get("margin_verified") is not True
                or not all(integer(term.get(f),1) for f in ("short_risk_bps","collateral_bps","initial_margin_bps"))
                or not integer(r.get("borrow_qty")) or type(r.get("shortable")) is not bool
                or not 0<=D(str(r["borrow_apr"]))<=1):
            return "loan_locked"
        if not 0<=(now-stamp(r["borrow_at"])).total_seconds()<=180:
            return "stale_loan"
        if not stamp(term["from"])<=now<stamp(term["until"]):
            return "loan_expired"
        if old and (stamp(old["until"])<now or stamp(term["from"])>stamp(last)):
            return "loan_coverage_gap"
        if not old and a["assessment"]["direction"]=="SHORT" and (not r["shortable"] or r["borrow_qty"]<a["quote"]["lot"]):
            return "locate_unavailable"
    return None


def reserve(row):
    t = row["loan"]
    return max(t["short_risk_bps"],t["initial_margin_bps"],t["collateral_bps"])


def simulate(model,old,assets,weights,previous,now,rates,stress,stamp,s,state,balances=None):
    cash,qty,peak,worst,volume = old[:5]
    qty = qty.copy()
    ledger = old[5] if len(old)>5 else dict(accrual="0",borrow=0,events={},fees=0,dividends=0)
    packet = s["control_inputs"]["verified"]
    rows = packet["rows"]
    quotes = {k:a["quote"] for k,a in assets.items()}
    exchange = s["tariff"]["exchange_bps"]

    def costs(value,buy):
        return fee(value,rates[0 if buy else 1])+fee(value,exchange)

    # Carry the preceding observable mark and contract forward, never backfill today's rate.
    accrual = D(ledger["accrual"])
    if state.get("signed_at"):
        elapsed = D(str((now-stamp(state["signed_at"])).total_seconds()))
        for k,n in qty.items():
            if n<0:
                prior = state["loans"][k]
                accrual += -n*prior["ask"]*D(prior["apr"])*elapsed/YEAR
    charged = int(accrual.to_integral_value(rounding="ROUND_CEILING"))
    cash -= charged-ledger["borrow"]
    ledger.update(accrual=str(accrual),borrow=charged)
    pending = liability = 0
    for event in packet["dividends"]:
        if stamp(event["entitlement_at"])<=now:
            record = ledger["events"].setdefault(event["id"],dict(
                amount=qty.get(event["ticker"],0)*event["per_share_kop"],paid=False))
            if not record["paid"]:
                if stamp(event["paid_at"])<=now:
                    cash += record["amount"]
                    ledger["dividends"] += record["amount"]
                    record["paid"] = True
                else:
                    pending += record["amount"]
                    liability += min(0,record["amount"])

    if balances is not None:
        paid,receivable,liability,payments = balances[model]
        cash += paid-ledger["dividends"]
        pending = receivable+liability
        ledger.update(payments=payments,dividends=paid)

    def metrics(available,positions):
        marked = {k:n*quotes[k]["bid" if n>0 else "ask"] for k,n in positions.items() if n}
        close = sum(costs(abs(v),v<0) for v in marked.values())
        margin = sum(fee(-v,reserve(rows[k])) for k,v in marked.items() if v<0)
        short = -sum(v for v in marked.values() if v<0)
        equity = available+sum(marked.values())+pending-close
        free = available-short-margin-close+liability
        if balances is not None:
            # Hold additional cash for +20% short price and double margin rate.
            free -= fee(short,2000)+fee(margin,14000)
        return equity,free,marked,margin,short,close

    fills = {}
    plan = {}
    if previous and previous["status"]=="planned":
        when = stamp(previous["at"])
        if (now-when).total_seconds()<=LIMITS["max_plan_age_s"]:
            plan = previous["targets"]
    cap = 20 if model=="defensive" else 10
    denied = set()
    for k in sorted(plan,key=lambda k:abs(plan[k])>=abs(qty.get(k,0))):
        q = quotes[k]
        n = qty.get(k,0)
        target = plan[k]
        if n*target<0:
            target = 0
        change = target-n
        if not change or stamp(q["at"])<=when:
            continue
        buy = change>0
        price = q["ask" if buy else "bid"]
        lot = q["lot"]
        count = min(abs(change)//lot,q["depth_lots"])
        expanding = abs(target)>abs(n)
        if expanding and not buy:
            r = rows[k]
            if (not r.get("loan") or not r["shortable"] or
                    now+timedelta(seconds=300)>=stamp(r["loan"]["until"]) or
                    now>=stamp(previous["valid_until"][k])):
                count = 0
            else:
                count = min(count,max(0,r["borrow_qty"]+n)//lot)
        def trial(lots):
            delta = lots*lot*(1 if buy else -1)
            amount = abs(delta)*price
            charge = costs(amount,buy)
            balance = cash-delta*price-charge
            eq,free,marks,*_ = metrics(balance,{**qty,k:n+delta})
            ok = balance>=0 and (not expanding or
                (eq>0 and free*20>=eq and abs(marks.get(k,0))*cap<=eq
                 and sum(map(abs,marks.values()))*100<=95*eq))
            return ok,delta,amount,charge,balance
        lo,hi = 0,count
        while lo<hi:
            mid = (lo+hi+1)//2
            if trial(mid)[0]:
                lo = mid
            else:
                hi = mid-1
        _,delta,amount,charge,cash = trial(lo)
        if lo<count:
            denied.add(k)
        qty[k] = n+delta
        volume += amount
        ledger["fees"] += charge
        fills[k] = dict(shares=delta,fee_kop=charge,unfilled=change-delta)

    equity,free,marks,margin,short,close = metrics(cash,qty)
    peak = max(peak,equity)
    worst = max(worst,1-equity/peak)
    gross = sum(map(abs,marks.values()))
    sectors = {}
    for k,value in marks.items():
        sector = rows[k]["sector"]
        sectors[sector] = sectors.get(sector,0)+abs(value)
    breach = free*20<equity or equity<=0
    factor = D(".5") if model=="defensive" else D(1)
    targets,until = {},{}
    for k,q in quotes.items():
        n = qty.get(k,0)
        weight = weights.get(k,0)
        lot = q["lot"]
        size = int(max(equity,0)*abs(weight)*factor)//(lot*q["ask"])*lot
        if weight<0:
            r = rows[k]
            until[k] = r["loan"]["until"]
            size = -min(size,r["borrow_qty"]//lot*lot)
            if not r["shortable"] or now+timedelta(seconds=300)>=stamp(until[k]):
                size = 0
        if breach or (stress and model!="control") or n*size<0:
            size = 0
        targets[k] = size
    risk = dict(max_sector_ratio=max(sectors.values(),default=0)/equity if equity>0 else None,
                sector_breach=any(v*4>equity for v in sectors.values()),
                gross_kop=gross,net_kop=sum(marks.values()),short_kop=short,
                margin_kop=margin,free_kop=free,margin_breach=breach,limited=len(denied),
                borrow_kop=charged,dividends_kop=ledger["dividends"],pending_kop=pending,
                paid_fee_kop=ledger["fees"],close_fee_kop=close,adverse_20_kop=-gross/5,
                short_up20_kop=-short/5,mark="long_bid_short_ask",
                simulated_fills=sum(bool(x["shares"]) for x in fills.values()))
    if balances is not None:
        from .corporate import record_fills
        record_fills(ledger,model,now,fills)
        risk.update(receivable_kop=receivable,payable_kop=-liability,
                    stress_extra_kop=fee(short,2000)+fee(margin,14000))
    row = dict(status="planned",reason="margin_exit" if breach else "signed_synthetic",
               at=now.isoformat(),targets=targets,valid_until=until,simulated_fills=fills,
               shares=qty,cash_rub=cash/100,net_pnl_rub=(equity-START)/100,
               max_drawdown=worst,turnover=volume/START,risk_cost=risk)
    return row,[cash,qty,peak,worst,volume,ledger]


def checkpoint(state,s):
    packet = s["control_inputs"]["verified"]
    state["signed_at"] = s["as_of"]
    state["event_hashes"] = {e["id"]:digest(e) for e in packet["dividends"]}
    state["loans"] = {k:dict(ask=a["quote"]["ask"],apr=str(packet["rows"][k]["borrow_apr"]),
                          until=packet["rows"][k]["loan"]["until"])
                      for k,a in s["assets"].items()
                      if any(state[m][1].get(k,0)<0 for m in ("control","adaptive","defensive","v2"))}
