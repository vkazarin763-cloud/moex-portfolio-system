"""Synthetic strategy packet shared by parity tests and the isolated demo."""
import json
from .control import PIN, UNITS, digest

AT = "2026-12-20T12:00:00+00:00"


def fixture(strategy):
    identity = strategy.checkpoint()["identity"]
    quotes, rows = {}, {}
    for k in ("AFKS","GAZP","SBER"):
        issuer = next(g["issuer_key"] for g in identity["issuer_groups"] if k in g["tickers"])
        isin = next(i["isin"] for i in identity["instruments"] if i["secid"] == k)
        quotes[k] = dict(at=AT,open=True,level=1,isin=isin,lot=10,tick=.01,bid=100,ask=100,turnover=20000000)
        primary = dict(issuer_key=issuer,accounting_basis="IFRS_GROUP_TTM",unit="RUB",
                       reporting_currency="RUB",period_start="2025-10-01",period_end="2026-09-30",
                       cfo=500,capex=100,fcf=400)
        if k == "GAZP":
            primary.update(cfo=0,fcf=-100)
        rows[k] = dict(**primary,primary=primary.copy(),approved=True,sector="fixture",isin=isin,
                       published=AT,retrieved=AT,sha256="a"*64,url="https://example.org",
                       lot=10,broker_at=AT,tradable=True,nonqualified_allowed=True,events_clear=True,
                       events_at=AT,revenue=4000,profit=200,net_debt=20,ebitda=300,shares=50,
                       dividend_ps=0,roe=.2,previous_fcf=100,share_basis_verified=True,
                       valuation_verified=True,value_12m={"GAZP":50,"AFKS":140,"SBER":100}[k],
                       shortable=True,borrow_at=AT,borrow_apr=".1",borrow_qty=20)
    return dict(research=dict(at=AT,reports=dict(recalculated_count=3),discovery=dict(status="complete")),
                verified=dict(research_revision=1,rows=rows),market=dict(observed=AT,errors={},quotes=quotes),
                news=dict(at=AT,complete=True,watch=[]),book=dict(at=AT,cash=10000000,positions={"SBER":10}))


def pack(payload):
    slots = {k:dict(source="fixture",revision=1,as_of=AT,payload=v,sha256=digest(v)) for k,v in payload.items()}
    d = dict(schema="exact-control/1",strategy=PIN,units=UNITS,mode="synthetic",as_of=AT,
             universe=["AFKS","GAZP","SBER"],slots=slots)
    return json.dumps(dict(d,sha256=digest(d))).encode()
