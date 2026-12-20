"""Indicative perpetual/quarterly futures comparison, read-only.

Explicit equity aliases from MOEX contract descriptions; quotes from Finam only.
No assumed convergence of perpetual vs quarterly; no fills or margin claims.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from decimal import Decimal as D
from math import lcm
import json
import os
import time
from urllib.parse import quote

from arbitrage.carry_scan import catalog,NAME,integral,decimal_field
from arbitrage.finam_probe import request,SYMBOL
from arbitrage.native_spread import signed_book
from arbitrage.market_data import timestamp_ms

ALIASES={"SBERF@RTSX":("SBRF","SBER"),"GAZPF@RTSX":("GAZR","GAZP")}
RATE=D(".0008")
RESERVE=D(".001")


def pairs(assets,year,month):
    active={a["symbol"]:a for a in assets if a.get("mic")=="RTSX"
            and a.get("type")=="FUTURES" and isinstance(a.get("symbol"),str)
            and SYMBOL.fullmatch(a["symbol"]) and a["symbol"].endswith("@RTSX")}
    out=[]
    for perp,aliases in ALIASES.items():
        if perp not in active:
            continue
        dated=[]
        for symbol,a in active.items():
            m=NAME.fullmatch(str(a.get("name","")))
            if m and m[1] in aliases and (2000+int(m[3]),int(m[2]))>=(year,month):
                dated.append((2000+int(m[3]),int(m[2]),symbol))
        out.extend((perp,x[2]) for x in sorted(dated)[:2])
    return out


def spec(symbol,s,perpetual,now):
    if (s.get("ticker")!=symbol.split("@")[0] or s.get("mic")!="RTSX"
            or s.get("type")!="FUTURES" or s.get("quote_currency")!="RUB"):
        raise ValueError("metadata mismatch")
    details=s["future_details"]
    size=integral(details["contract_size"])
    if integral(s["lot_size"])!=size:
        raise ValueError("ambiguous lot size")
    # Only the verified linear metadata patterns, no arbitrary multiplier inference.
    multiplier=D(size if perpetual else 1)
    if abs(decimal_field(s["price_cost"])-multiplier)>D(".00000001"):
        raise ValueError("unsupported price multiplier")
    expiry=details.get("expiration_date")
    if perpetual:
        if expiry or s.get("expiration_date"):
            raise ValueError("perpetual has expiry")
    elif not expiry or timestamp_ms(expiry)<=now:
        raise ValueError("expired or unknown expiry")
    return size,multiplier/D(size)


def economics(pbook,dbook,psize,dsize,*,funding_receipt_per_share=D(0)):
    # Books normalized to RUB per underlying share, funding signed for LONG perp.
    pb,pa=pbook[:2]
    db,da=dbook[:2]
    if not 0<pb<pa or not 0<db<da:
        raise ValueError("invalid quotes")
    h=lcm(psize,dsize)
    pm,dm=(pb+pa)/2,(db+da)/2
    friction=(pa-pb)+(da-db)
    out={}
    for narrow in (True,False):
        # Hypothesis: left mid stays fixed, right mid moves favorably;
        # widths stay fixed. For narrowing, dated is sold at entry.
        # For widening, dated is sold at exit, so fee varies with its price.
        name="long_perp_short_dated" if narrow else "short_perp_long_dated"
        fees=RATE*(pb+db) if narrow else RATE*(pb+db)
        reserve=RESERVE*(pa+db if narrow else pb+da)
        funding=funding_receipt_per_share if narrow else -funding_receipt_per_share
        required=(friction+fees+reserve-funding)/(D(1) if narrow else D(1)-RATE)
        # Exact signed modeled net for no change and for specified mid-spread moves.
        scenarios={}
        for bps in (0,10,25,50,100):
            move=pm*D(bps)/10000
            net=h*(move-friction-fees-reserve+funding-(RATE*move if not narrow else D(0)))
            if narrow and db-move<=0:
                continue
            scenarios[str(bps)]=str(net)
        out[name]=dict(entry_basis=str(db-pa if narrow else da-pb),
            break_even_favorable_move_per_share=str(required),
            break_even_bps=str(required/pm*10000),net_by_favorable_move_bps=scenarios)
    return dict(hedge_units=h,perpetual_contracts=h//psize,dated_contracts=h//dsize,
        mid_basis=str(dm-pm),roundtrip_spread_friction=str(h*friction),
        gross_reference_notional=str(h*(pm+dm)),funding_receipt_long_perp_per_share=str(funding_receipt_per_share),
        directions=out,margin_verified=False,quantity_verified=False,tariff_verified=False,
        dividend_adjustment_included=False,trade_enabled=False)


def main():
    token=request("/v1/sessions",secret=os.environ["FINAM_SECRET"])[0]["token"]
    details=request("/v1/sessions/details",token=token)[0]
    ids=details.get("account_ids",details.get("accountIds"))
    if not isinstance(ids,list) or len(ids)!=1 or not isinstance(ids[0],str) or not ids[0]:
        raise ValueError("single account required")
    account=quote(ids[0],safe="")
    date=datetime.now(timezone.utc)
    selected=pairs(catalog(token),date.year,date.month)
    print(json.dumps({"perp_dated_pairs":selected}))
    counts=Counter()
    rows=[]
    def get_spec(s):
        return request("/v1/assets/"+s+"?account_id="+account,token=token)[0]
    def get_book(s):
        start=time.time_ns()//1000000
        data,_=request("/v1/instruments/"+s+"/orderbook",token=token)
        end=time.time_ns()//1000000
        return signed_book(s,data),start,end
    with ThreadPoolExecutor(max_workers=2) as pool:
        for p,d in selected:
            try:
                a,b=[f.result() for f in (pool.submit(get_spec,p),pool.submit(get_spec,d))]
                now=time.time_ns()//1000000
                pn,ps=spec(p,a,True,now)
                dn,ds=spec(d,b,False,now)
                x,y=[f.result() for f in (pool.submit(get_book,p),pool.submit(get_book,d))]
                end=max(x[2],y[2])
                start=min(x[1],y[1])
                if end-start>2000 or max(x[1],y[1])>min(x[2],y[2]):
                    counts["slow_or_nonoverlap"]+=1
                    continue
                stamps=[x[0][2],y[0][2]]
                if max(stamps)>end:
                    counts["future_timestamp"]+=1
                    continue
                pq=tuple(v*ps for v in x[0][:2])
                dq=tuple(v*ds for v in y[0][:2])
                pm=sum(pq)/2
                # Illustrative cumulative funding cash-flow scenarios, NOT forecasts.
                # 5 bps on perp notional, positive receipt for long / negative for short.
                sensitivities={str(bps):economics(pq,dq,pn,dn,
                    funding_receipt_per_share=pm*D(bps)/10000) for bps in (-5,0,5)}
                r=dict(pair=[p,d],perpetual_quotes=list(map(str,pq)),dated_quotes=list(map(str,dq)),
                    request_span_ms=end-start,oldest_top_age_ms=end-min(stamps),
                    top_skew_ms=max(stamps)-min(stamps),
                    strict_freshness=(end-min(stamps)<=2000 and max(stamps)-min(stamps)<=1000),
                    funding_sensitivity=sensitivities,indicative_only=True)
                rows.append(r)
                counts["modeled"]+=1
                counts["strict_freshness"]+=int(r["strict_freshness"])
                print(json.dumps({"perp_dated_research":r}))
            except Exception as exc:
                counts["rejected"]+=1
                print(json.dumps({"pair_rejected":[p,d],"error":type(exc).__name__,"http_status":getattr(exc,"code",None)}))
            time.sleep(.3)
    print(json.dumps({"perp_dated_summary":dict(counts),"selected":len(selected)}))
    with open("perp-dated-research.json","x",encoding="utf-8") as f:
        json.dump({"counts":dict(counts),"rows":rows},f,indent=2)
    return int(not rows)


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"error":type(exc).__name__,"http_status":getattr(exc,"code",None)}))
        raise SystemExit(1)
