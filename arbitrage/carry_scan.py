"""Read-only dated equity-future research; no execution or permission claims.

Exact catalog name match is a discovery heuristic, not verified deliverable.
REST snapshots and quote widths are indicative; displayed volume units unknown.
Annual financing rates are scenarios, not Finam tariff quotes.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from math import lcm
import json
import os
import re
import time
from urllib.parse import quote

from arbitrage.finam_probe import request, SYMBOL
from arbitrage.market_data import timestamp_ms
from arbitrage.rest_verify import rest_fingerprint

NAME = re.compile(r"([A-Z0-9]+)-(1[0-2]|[1-9])\.([0-9]{2})\Z")
YEAR_MS = D(365*86400000)
# Priority only controls request budget; no liquidity classification is claimed.
PRIORITY = ("LKOH","ROSN","SBER","GAZP","GMKN","NVTK","TATN","VTBR",
            "YDEX","T","MOEX","CHMF","NLMK","ALRS","PLZL","SNGS",
            "SNGSP","MTSS","MAGN","AFLT")


def candidates(assets, now_year, now_month, limit=20):
    stocks={a["symbol"].split("@")[0]:a["symbol"] for a in assets
            if a.get("mic")=="MISX" and a.get("type")=="EQUITIES"
            and isinstance(a.get("symbol"),str) and SYMBOL.fullmatch(a["symbol"])
            and a["symbol"].endswith("@MISX")}
    nearest={}
    for a in assets:
        s=a.get("symbol")
        if a.get("mic")!="RTSX" or a.get("type")!="FUTURES" or not isinstance(s,str) or not SYMBOL.fullmatch(s) or not s.endswith("@RTSX"):
            continue
        m=NAME.fullmatch(str(a.get("name","")))
        if not m or m[1] not in stocks:
            continue
        y,month=2000+int(m[3]),int(m[2])
        # Include current month; actual expiry timestamp is checked later.
        if (y,month)<(now_year,now_month):
            continue
        nearest.setdefault(m[1],[]).append((y,month,s))
    order=sorted(nearest,key=lambda k:(PRIORITY.index(k) if k in PRIORITY else len(PRIORITY),k))
    return [(stocks[k],min(nearest[k])[2]) for k in order[:limit]],len(order)


def decimal_field(v):
    if isinstance(v,dict):
        v=v["value"]
    x=D(str(v))
    if not x.is_finite() or x<=0:
        raise ValueError("invalid positive field")
    return x


def integral(v):
    x=decimal_field(v)
    if x!=x.to_integral_value():
        raise ValueError("fractional contract size")
    return int(x)


def specs(stock,future,ss,fs):
    for sym,sp,typ in ((stock,ss,"EQUITIES"),(future,fs,"FUTURES")):
        if (sp.get("ticker")!=sym.split("@")[0] or sp.get("mic")!=sym.split("@")[1]
                or sp.get("type")!=typ or sp.get("quote_currency")!="RUB"):
            raise ValueError("instrument metadata mismatch")
    lot=integral(ss["lot_size"])
    details=fs["future_details"]
    contract=integral(details["contract_size"])
    if integral(fs["lot_size"])!=contract:
        raise ValueError("ambiguous contract size")
    # Restrict to the known linear whole-ruble futures multiplier pattern.
    # No guessing of unusual tick-value definitions or perpetual contracts.
    if abs(decimal_field(fs["price_cost"])-1)>D("0.00000001"):
        raise ValueError("unsupported future multiplier")
    if abs(decimal_field(ss["price_cost"])-1)>D("0.00000001"):
        raise ValueError("unsupported stock multiplier")
    expiry=timestamp_ms(details["expiration_date"])
    return lot,contract,expiry


def scenario(stock,future,lot,contract,expiry,now,sbook,fbook):
    if expiry<=now:
        raise ValueError("expired")
    h=lcm(lot,contract)
    sb,sa=sbook[:2]
    fb,fa=(x/D(contract) for x in fbook[:2])
    if not (0<sb<sa and 0<fb<fa):
        raise ValueError("bad prices")
    # Conditional cash-and-carry only: buy stock, sell future.
    # Exit stock midpoint and convergence with observed half-widths.
    midpoint=(sb+sa)/2
    exit_stock=sb
    exit_future=midpoint+(fa-fb)/2
    gross=h*(exit_stock-sa+fb-exit_future)
    fees=h*(exit_stock*D(".0028")+fb*D(".0008"))
    reserve=h*(sa+fb)*D(".001")
    net=gross-fees-reserve
    cash=h*sa
    years=D(expiry-now)/YEAR_MS
    sensitivity={str(r):str(net-cash*r*years) for r in map(D,("0","0.10","0.20","0.30"))}
    return dict(pair=stock+"/"+future,stock_lots=h//lot,futures_contracts=h//contract,
        days=str(years*365),stock_cash=str(cash),gross=str(gross),broker_fee=str(fees),
        reserve=str(reserve),net_before_carry=str(net),net_by_annual_financing=sensitivity,
        break_even_annual_financing=str(net/(cash*years)),
        assumed_dividend_receipt="0",extra_margin_funding_included=False,
        delivery_verified=False,depth_verified=False,tariff_verified=False,
        qualification_verified=False,trade_enabled=False)


def catalog(token):
    out={}
    cursor=0
    seen=set()
    for _ in range(100):
        p="/v1/assets/all?only_active=true"+("&cursor="+str(cursor) if cursor else "")
        data,_=request(p,token=token)
        for a in data["assets"]:
            if isinstance(a.get("symbol"),str):
                out[a["symbol"]]=a
        cursor=int(data.get("next_cursor",data.get("nextCursor",0)))
        if not cursor:
            return list(out.values())
        if cursor<0 or cursor in seen:
            raise ValueError("invalid cursor")
        seen.add(cursor)
    raise ValueError("catalog truncated")


def main():
    from datetime import datetime,timezone
    token=request("/v1/sessions",secret=os.environ["FINAM_SECRET"])[0]["token"]
    details=request("/v1/sessions/details",token=token)[0]
    ids=details.get("account_ids",details.get("accountIds"))
    if not isinstance(ids,list) or len(ids)!=1 or not isinstance(ids[0],str) or not ids[0]:
        raise ValueError("single account required")
    account=quote(ids[0],safe="")
    assets=catalog(token)
    date=datetime.now(timezone.utc)
    pairs,total=candidates(assets,date.year,date.month)
    print(json.dumps({"catalog_assets":len(assets),"matched_underlyings":total,"selected_pairs":pairs}))
    counts=Counter()
    rows=[]
    def get_spec(s):
        return request("/v1/assets/"+s+"?account_id="+account,token=token)[0]
    def get_book(s):
        start=time.time_ns()//1000000
        p,_=request("/v1/instruments/"+s+"/orderbook",token=token)
        end=time.time_ns()//1000000
        return rest_fingerprint(s,p),start,end
    with ThreadPoolExecutor(max_workers=2) as pool:
        for stock,future in pairs:
            try:
                a,b=[f.result() for f in (pool.submit(get_spec,stock),pool.submit(get_spec,future))]
                lot,contract,expiry=specs(stock,future,a,b)
                x,y=[f.result() for f in (pool.submit(get_book,stock),pool.submit(get_book,future))]
                if x[0] is None or y[0] is None:
                    raise ValueError("missing two-sided book")
                now=max(x[2],y[2])
                if now-min(x[1],y[1])>2000 or max(x[1],y[1])>min(x[2],y[2]):
                    counts["slow_or_nonoverlap"]+=1
                    continue
                row=scenario(stock,future,lot,contract,expiry,now,x[0],y[0])
                row["request_span_ms"]=now-min(x[1],y[1])
                row["observed_at_ms"]=now
                rows.append(row)
                counts["modeled"]+=1
            except Exception as exc:
                counts["rejected"]+=1
                print(json.dumps({"pair_rejected":[stock,future],"error":type(exc).__name__,"http_status":getattr(exc,"code",None)}))
            time.sleep(.3)
    rows.sort(key=lambda r:D(r["break_even_annual_financing"]),reverse=True)
    for r in rows:
        print(json.dumps({"carry_scenario":r}))
    print(json.dumps({"carry_scan_summary":dict(counts),"selected":len(pairs)}))
    with open("carry-scenarios.json","x",encoding="utf-8") as f:
        json.dump({"counts":dict(counts),"rows":rows},f,indent=2)
    return int(not rows)


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"error":type(exc).__name__,"http_status":getattr(exc,"code",None)}))
        raise SystemExit(1)
