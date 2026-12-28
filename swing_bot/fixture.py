"""Artificial prices and sessions. No actual ticker or history."""
from datetime import datetime,timedelta,timezone
from .engine import RULES
START_AT=datetime(2026,2,20,10,0,tzinfo=timezone.utc)

def bars(mode,sign,now=START_AT):
    count=RULES[mode][0];mins=RULES[mode][5];out=[]
    for i in range(count):
        back=count-1-i
        if mins==1440:
            end=now-timedelta(days=back+1,hours=1);session=99-back
        elif mins==60:
            day,slot=divmod(back,5);end=now-timedelta(days=day,hours=slot,minutes=1);session=100-day
        else:
            end=now-timedelta(minutes=1+back*mins);session=100
        value=10000-sign*back*10
        out.append(dict(seq=i,session=session,end=end.isoformat(),known_at=end.isoformat(),index_end=end.isoformat(),
                        open=value-sign,high=value+2,low=value-2,close=value,volume=2000 if back==0 else 1000,index=10000))
    return out

def q(now,price=10000,depth=1000):
    return dict(at=now.isoformat(),bid=price-1,ask=price+1,lot=1,depth_lots=depth,synthetic_borrow_shares=1000,events_clear=True)

def step(now,session,remaining,frames=None,quote=True,price=10000,depth=1000):
    return dict(at=now.isoformat(),session=session,minutes_to_close=remaining,
                quotes={k:q(now,price,depth) for k in ("TESTL","TESTS")} if quote else {},
                frames=frames or {},benchmark=dict(at=now.isoformat(),stock=100000,bond=100000+session-100),regime={m:dict(value="RANGE",at=now.isoformat()) for m in RULES})

def demo():
    first=START_AT
    frames={k:{m:bars(m,n,first) for m in RULES} for k,n in (("TESTL",1),("TESTS",-1))}
    steps=[step(first,100,360,frames),step(first+timedelta(minutes=1),100,359),
           step(first+timedelta(minutes=350),100,10)]
    for i in range(1,40):
        steps.append(step(first+timedelta(days=i,minutes=350),100+i,10))
    return dict(schema="swing-synthetic/1",synthetic=True,trade_enabled=False,
                ideas={k:dict(direction=d,thesis="ACTIVE",known_at=(first-timedelta(days=1)).isoformat())
                         for k,d in (("TESTL","LONG"),("TESTS","SHORT"))},steps=steps)
