"""Closed synthetic scenario. No caller-controlled packets or credential inputs."""
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from portfolio_engine.paper.book import initial
from portfolio_engine.tests.test_experimental_paper import envelope,gate,quotes,OPEN
from portfolio_engine.tests.entry_fixture import bind

START=datetime(2026,12,22,10,tzinfo=timezone.utc)
ENGINE="f08c41b5a421b331d684816fa7738ba3bfba1302"


def seed():
    b=initial(Decimal(100000))
    at=START.isoformat()
    b.update(last=at,cash="97100",turnover="4100")
    for i in range(41):
        t="T"+str(i)
        n=1 if i<35 else -1
        b["positions"][t]=dict(qty=n,avg="100",issuer="mock-"+t,mark="100",mark_at=at,
                               reason="PRIVATE_CANARY",risk="fixture",execution_allowed=False)
        b["fills"].append(dict(id=str(i),ticker=t,qty=n,at=at,quote=at,price="100",
                               action="open",indicative=True,execution_allowed=False))
    return b


def page(seq,now,symbols):
    row=dict(id=1,source="fixture",version=1,title="Прогноз",symbols=["TEST@MISX"],
             published_at=now-30,received_at=now-20)
    items=[]
    if seq==3:
        items=[dict(row,id=i) for i in range(1,14)]
        items.extend([dict(row,id=14,title="Отзыв лицензии"),
                      dict(row,id=15),dict(row,id=15,title="Дефолт")])
    return dict(status=200,complete=True,axis="received_at",cursor="",next_cursor="",
                window=[int(START.timestamp()),now],symbols=sorted(symbols),items=items)


def instruments(book,now):
    at=now.isoformat()
    return {t:dict(symbol=t,currency="RUB",unit="share",source="FINAM",
                   bid="100" if p["qty"]>0 else "99.9",ask="100" if p["qty"]<0 else "100.1",
                   bid_at=at,ask_at=at,known_at=at,timestamp=at)
            for t,p in book["positions"].items()}
