"""Finam account/order diagnostic: GET only, no trading calls.

Source: FinamWeb/finam-trade-api at 0570b88bed946d0f39246cd9a75c65e58de28bec.
Account positions may include theoretical positions from working orders.
Available cash may include credit; never treat it as verified free margin.
No raw account responses, IDs, money amounts or symbols in public CI logs.
"""
import json
import os
import re
import time
from decimal import Decimal as D
from urllib.request import Request,build_opener
from urllib.parse import quote

from arbitrage.finam_probe import BASE,NoRedirect,request,SYMBOL

ID=re.compile(r"[A-Za-z0-9_.-]+\Z")


def decimal_field(obj):
    if not isinstance(obj,dict) or not isinstance(obj.get("value"),str):
        raise ValueError("invalid Decimal wrapper")
    x=D(obj["value"])
    if not x.is_finite():
        raise ValueError("nonfinite")
    return x


def field(obj,snake,camel=None,default=None):
    if camel and snake in obj and camel in obj and obj[snake]!=obj[camel]:
        raise ValueError("conflicting field aliases")
    return obj.get(snake,obj.get(camel,default))


def read_account(account,token,orders=False):
    if not isinstance(account,str) or not ID.fullmatch(account) or not isinstance(token,str) or not token or type(orders) is not bool:
        raise ValueError("invalid account request")
    path="/v1/accounts/"+quote(account,safe="")+("/orders" if orders else "")
    started=time.monotonic()
    req=Request(BASE+path,method="GET",headers={"Authorization":"Bearer "+token})
    with build_opener(NoRedirect()).open(req,timeout=15) as response:
        raw=response.read(5_000_001)
    if len(raw)>5_000_000:
        raise ValueError("response exceeds limit")
    payload=json.loads(raw)
    if not isinstance(payload,dict):
        raise ValueError("invalid response")
    return payload,round((time.monotonic()-started)*1000)


def parse_account(payload,account):
    if field(payload,"account_id","accountId")!=account:
        raise ValueError("account mismatch")
    positions=payload.get("positions",[])
    cash=payload.get("cash",[])
    if not isinstance(positions,list) or not isinstance(cash,list):
        raise ValueError("bad account collections")
    qty={}
    for p in positions:
        s=p["symbol"]
        if not isinstance(s,str) or not SYMBOL.fullmatch(s) or s in qty:
            raise ValueError("unknown or duplicate position")
        qty[s]=decimal_field(p["quantity"])
    currencies=set()
    rub_cash=None
    for m in cash:
        c=field(m,"currency_code","currencyCode")
        if not isinstance(c,str) or not re.fullmatch(r"[A-Z]{3}",c) or c in currencies:
            raise ValueError("bad cash currency")
        currencies.add(c)
        units=m.get("units","0")
        nanos=m.get("nanos",0)
        if not isinstance(units,str) or not re.fullmatch(r"-?\d+",units) or type(nanos) is not int or abs(nanos)>=10**9:
            raise ValueError("bad Money")
        u=int(units)
        if u*nanos<0:
            raise ValueError("inconsistent Money sign")
        if c=="RUB":
            rub_cash=D(u)+D(nanos)/D(10**9)
    portfolios=[(k,field(payload,k,c)) for k,c in
        (("portfolio_mc","portfolioMc"),("portfolio_forts","portfolioForts"),("portfolio_mct","portfolioMct"))]
    present=[(k,v) for k,v in portfolios if v is not None]
    if len(present)!=1 or not isinstance(present[0][1],dict):
        raise ValueError("unsupported portfolio")
    kind,data=present[0]
    available=field(data,"available_cash","availableCash")
    available=decimal_field(available) if available is not None else None
    margin={}
    for k,c in (("initial_margin","initialMargin"),("maintenance_margin","maintenanceMargin"),("money_reserved","moneyReserved")):
        v=field(data,k,c)
        if v is not None:
            margin[k]=decimal_field(v)
            if margin[k]<0:
                raise ValueError("negative margin")
    return dict(portfolio=kind,positions=qty,rub_cash=rub_cash,available_cash=available,margin=margin,
        positions_may_include_working_orders=True,margin_verified=False)


def parse_orders(payload,account):
    orders=payload.get("orders",[])
    if not isinstance(orders,list):
        raise ValueError("bad orders")
    result={}
    for o in orders:
        oid=field(o,"order_id","orderId")
        status=o.get("status")
        if not isinstance(oid,str) or not oid or oid in result or not isinstance(status,str) or not status.startswith("ORDER_STATUS_"):
            raise ValueError("unknown order identity or status")
        order=o.get("order")
        sltp=field(o,"sltp_order","sltpOrder")
        if (order is None)==(sltp is None):
            raise ValueError("ambiguous order body")
        body=order if order is not None else sltp
        aid=field(body,"account_id","accountId")
        if aid is not None and aid!=account:
            raise ValueError("order account mismatch")
        result[oid]=status
    return result


def diagnostic(secret):
    token=request("/v1/sessions",secret=secret)[0]["token"]
    details=request("/v1/sessions/details",token=token)[0]
    ids=field(details,"account_ids","accountIds")
    if not isinstance(ids,list) or len(ids)!=1 or not isinstance(ids[0],str) or not ID.fullmatch(ids[0]):
        raise ValueError("single account required")
    account=ids[0]
    a,at=read_account(account,token)
    o,ot=read_account(account,token,orders=True)
    parsed=parse_account(a,account)
    orders=parse_orders(o,account)
    # No account-specific monetary values, counts or order details in CI logs.
    print(json.dumps(dict(account_read="ok",orders_read="ok",account_rtt_ms=at,
        orders_rtt_ms=ot,positions_schema_ok=True,orders_schema_ok=True,
        margin_fields_present=bool(parsed["margin"]),
        available_cash_field_present=parsed["available_cash"] is not None,
        positions_may_include_working_orders=True,
        atomic_snapshot=False,margin_verified=False,trade_enabled=False)))


if __name__=="__main__":
    try:
        diagnostic(os.environ["FINAM_SECRET"])
    except Exception as exc:
        print(json.dumps(dict(error=type(exc).__name__,http_status=getattr(exc,"code",None),
            trade_enabled=False)))
        raise SystemExit(1)
