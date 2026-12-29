"""Deterministic demo only. No external input, persistence or transport."""
import argparse
from dataclasses import replace
from datetime import timedelta
from portfolio_engine.tests.test_experimental_paper import NOW, gate, quotes, envelope, OPEN, CLOSE
from portfolio_engine.tests.entry_fixture import bind
from .planner import select, evidence, current


def stamp(seconds):
    return (NOW - timedelta(seconds=seconds)).isoformat()


def sample(stage="start"):
    account="fixture-A"
    at=stamp(5)
    inst=dict(issuer="INN:0000000001",isin="RU0000000001",lot=1,tick=1,
              sector="energy",type="equity",name="Учебная компания",at=at,bid=9990,ask=10000)
    amounts={"start":[10000],"plus":[10000,2500],"more":[10000,2500,2500],
             "withdraw":[10000,2500,2500,-5000],"tiny":[100]}
    flows=[dict(id=str(i),account=account,at=stamp(600-i),amount=v*100,settled=True)
           for i,v in enumerate(amounts.get(stage,[10000]))]
    cash=sum(f["amount"] for f in flows)
    a=dict(account=account,scope="synthetic/1",currency="RUB",cash_basis="own_settled_net_of_orders",
           complete=True,margin=False,origin="flat",at=at,session_end=stamp(-3600),
           news="pending" if stage=="watch" else "clear",session="open",review="enter",
           horizon_days=365,scenario=dict(isin=inst["isin"],at=stamp(60),days=365,
                                         unit="kop/share",exit_bid=13500),
           cash_bps=1500,BUY=0,SELL=28,exchange=1,instruments={"TEST":inst},
           flows=flows,orders=[],fills=[],cash=cash,available=cash,nav=cash,
           actual=dict(TEST=0),projected=dict(TEST=0),sellable=dict(TEST=0))
    if stage in ("partial","cancelled","exit"):
        partial=stage=="partial"
        a["orders"].append(dict(id="o",account=account,at=stamp(400),ticker="TEST",side="BUY",
                                shares=10,filled=4,limit=10000,status="partial" if partial else "cancelled"))
        a["fills"].append(dict(id="f",account=account,at=stamp(300),order="o",shares=4,
                               price=10000,fee=4,settled=True))
        a.update(cash=959996,available=899990 if partial else 959996,nav=999956,
                 actual=dict(TEST=4),projected=dict(TEST=10 if partial else 4),sellable=dict(TEST=4))
        if stage=="exit":
            a["review"]="thesis_invalidated"
    return a


def fixture(a):
    # Mock external reviewers only here. Never use to attest imported data.
    p=envelope(rows=[gate(trade_lot_size=str(a["instruments"]["TEST"]["lot"]))])
    q=quotes()
    choice=OPEN if a["review"]=="enter" else CLOSE
    d=bind(a,p,q,choice,NOW)
    q["quotes"]["TEST"].update(bid_shares=1000,ask_shares=1000)
    proof=replace(d.review.financial[0],scenario=evidence.digest(a["scenario"]))
    return a,p,q,replace(d,review=replace(d.review,financial=(proof,)),
                         observation=evidence.digest([d.intent,q])),choice


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("stage",choices="start plus more withdraw tiny watch partial cancelled exit".split())
    snapshot=fixture(sample(parser.parse_args().stage))
    draft=select([snapshot],NOW)
    print(draft.text() if current(draft,snapshot,NOW) else "СИНТЕТИКА | WATCH | проекта нет")


if __name__=="__main__":
    main()
