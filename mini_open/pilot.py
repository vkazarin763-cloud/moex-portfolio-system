"""December 2026 M15 research only. No prices or provider payloads in output."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from statistics import median, mean
from http.client import HTTPSConnection
from urllib.parse import urlencode
import json, os, re, sys, time

MSK = timezone(timedelta(hours=3))
from hashlib import sha256
days=[date(2026,12,n) for n in range(4,31) if date(2026,12,n).weekday()<5]
# Same three-business-day roll as d71619f / 7f108100 Q4 study.
# Last circulation dates 29 Dec, 17 Dec, 18 Dec, 17 Dec, 4 Jan.
# https://www.moex.com/n107603 and /ru/derivatives/unified-trading-session
plan=dict(NGM=('NRZ6','NRF7',24),PLZLM=('PXZ6','PXH7',14),
          SILVM=('S1Z6','S1H7',15),CHMFM=('CKZ6','CKH7',14),BRM=('BMF7','BMG7',28))
symbols={s:[d for d in days if (d.day<roll)==(s==a)]
         for a,b,roll in plan.values() for s in (a,b)}
END=18*60+45
COSTS=(D('0.30'),D('0.50'))

def check(ok):
    if not ok:
        raise ValueError()

def instant(x):
    t = datetime.fromisoformat(x)
    check(t.tzinfo is not None)
    return t.astimezone(MSK)

def num(x):
    if isinstance(x,dict):
        x=x['value']
    check(type(x) in (str,int,D) and re.fullmatch(r'-?[0-9]{1,14}(?:\.[0-9]{1,12})?',str(x)))
    return D(x)

def parse(payload,s):
    check(payload['symbol']==s+'@RTSX')
    bars=payload['bars']
    check(isinstance(bars,list) and len(bars)<2000)
    out={}
    for b in bars:
        t=instant(b['timestamp'])
        check(t.minute%15==t.second==t.microsecond==0)
        d=t.date()
        m=t.hour*60+t.minute
        if d not in symbols[s] or not 420<=m<END:
            continue
        grid=out.setdefault(d,{})
        if m in grid:
            grid[m]=None
            continue
        try:
            o,h,l,c,v=[num(b[k]) for k in ('open','high','low','close','volume')]
            check(v>0 and int(v)==v and 0<l<=min(o,c)<=max(o,c)<=h)
            grid[m]=(o,h,l,c)
        except (ValueError,TypeError,KeyError):
            grid[m]=None
    return out

def simulate(tail,side):
    # Linear futures price P&L in % of entry notional. No leverage or compounding.
    entry=tail[0][0]
    def move(price):
        return (price-entry)*side*100/entry
    # Counterfactual excursions through cutoff, including bars after exit.
    path=[(move(o),move(h if side==1 else l),move(l if side==1 else h))
          for o,h,l,c in tail]
    mfe=max(x[1] for x in path)
    mae=min(x[2] for x in path)
    for gap,best,worst in path:
        if gap<=D('-0.75'):
            return gap,'stop',mfe,mae
        if gap>=1:
            return D(1),'target',mfe,mae
        if worst<=D('-0.75'):
            return D('-0.75'),'stop',mfe,mae
        if best>=1:
            return D(1),'target',mfe,mae
    return move(tail[-1][3]),'time',mfe,mae

def evaluate(grid,start):
    if any(not grid.get(t) for t in range(start,END,15)):
        return 'censored'
    a,b=grid[start],grid[start+15]
    hi=max(a[1],b[1])
    lo=min(a[2],b[2])
    control=(b[3]>a[0])-(b[3]<a[0])
    for t in range(start+30,14*60-15,15):
        close=grid[t][3]
        side=(close>hi)-(close<lo)
        if side:
            tail=[grid[k] for k in range(t+15,END,15)]
            return simulate(tail,side),simulate(tail,control) if control else None
    return 'none'

def fmt(x):
    return format(x,'.3f')

def outcomes(rows,cost):
    if not rows:
        return '-'
    net=[x[0]-cost for x in rows]
    streak=longest=0
    for x in net:
        streak=streak+1 if x<0 else 0
        longest=max(streak,longest)
    return '/'.join([str(sum(x>0 for x in net)),fmt(mean(net)),fmt(median(net)),
                     str(longest),fmt(sum(net))])

def report(data):
    for family in plan:
        a,b,roll=plan[family]
        for start in (420,600):
            results=[evaluate(data.get(a if d.day<roll else b,{}).get(d,{}),start) for d in days]
            trades=[r for r in results if isinstance(r,tuple)]
            rows=[x[0] for x in trades]
            print('STAT',family,start//60,len(rows),results.count('none'),results.count('censored'),
                  sum(x[1]=='target' for x in rows),sum(x[1]=='stop' for x in rows),
                  sum(x[2]>=1 for x in rows),fmt(max((x[2] for x in rows),default=D(0))) if rows else '-',
                  fmt(min(x[3] for x in rows)) if rows else '-',
                  *(outcomes(rows,k) for k in (D(0),*COSTS)))
            matched=[r for r in trades if r[1] is not None]
            print('CHECK',family,start//60,len(matched),
                  *(outcomes([r[j] for r in matched],COSTS[0]) for j in (0,1)),
                  *(outcomes([r[0] for r in period if isinstance(r,tuple)],COSTS[0])
                    for period in (results[:9],results[9:])))

def quota(rows):
    check(isinstance(rows,list))
    q,=[x for x in rows if x['name'] in ('MarketDataService.bars','MarketDataService.Bars')]
    for k in ('remaining','limit'):
        check(type(q[k]) in (str,int) and re.fullmatch('[0-9]{1,9}',str(q[k])))
    a,b=int(q['remaining']),int(q['limit'])
    check(b>=a>=len(symbols)+20)
    return a,b,instant(q['reset_time']) if 'reset_time' in q else None

def test():
    check(len(days)==19 and len(symbols)==10 and sum(map(len,symbols.values()))==95)
    check(symbols['NRF7'][0].day==24 and symbols['BMG7'][0].day==28)
    def bar(o,h,l,c):
        return tuple(map(D,(o,h,l,c)))
    flat=bar(98,99,97,99)
    grid={i:flat for i in range(420,END,15)}
    check(evaluate(grid,420)=='none')
    grid[450]=bar(99,130,96,100)
    grid[465]=bar(100,101,99,100)
    x,y=evaluate(grid,420)
    check(x==y and x[:2]==(D('-0.75'),'stop') and x[2]==1)
    check(simulate([bar(100,100,99,99)],-1)[1]=='target')
    check(simulate([flat,bar(101,102,100,101)],1)[1]=='stop')
    check(simulate([bar(100,100,100,100),bar(97,98,96,97)],1)[0]==-3)
    grid[450]=grid[465]=flat
    grid[825]=bar(99,100,99,100)
    check(evaluate(grid,420)=='none')
    del grid[600]
    check(evaluate(grid,420)=='censored')
    check(instant('2026-12-04T04:00:00Z').hour==7)
    check(quota([dict(name='MarketDataService.bars',limit='200',remaining='30')])[:2]==(30,200))
    print('PASS windows rolls stop dual gap short no-lookahead missing quota')

def request(path,token=None):
    conn=HTTPSConnection("api.finam.ru",timeout=9)
    headers={'Accept':'application/json'}
    if token:
        headers['Authorization']='Bearer '+token
    try:
        conn.request('GET' if token else 'POST',path,None if token else
                     json.dumps({'secret':os.environ.pop('FINAM_API_SECRET').strip()}),
                     dict(headers,**{'Content-Type':'application/json'}))
        with conn.getresponse() as r:
            print('HTTP',r.status,flush=True)
            if r.status in (400,404) and '/bars?' in path:
                return None
            check(r.status==200)
            raw=r.read(3000001)
            check(len(raw)<=3000000)
            if '/bars?' in path:
                print('DIGEST',path.split('/')[3].split('@')[0],sha256(raw).hexdigest())
            return json.loads(raw,parse_float=D)
    finally:
        conn.close()

def run():
    check(datetime.now(MSK).date()>days[-1] and len(symbols)<=15)
    token=request('/v1/sessions')['token']
    check(isinstance(token,str) and re.fullmatch('[A-Za-z0-9._~-]{1,8192}',token))
    deadline=time.monotonic()+55
    left,limit,reset=quota(request('/v1/usage',token)['quotas'])
    print('BARS_QUOTA',left,limit,'reset_present',bool(reset))
    data={}
    calls=0
    try:
        for s,dates in symbols.items():
            query=urlencode({'timeframe':'TIME_FRAME_M15',
                'interval.start_time':dates[0].isoformat()+'T04:00:00Z',
                'interval.end_time':dates[-1].isoformat()+'T15:45:00Z'})
            time.sleep(0.65)
            check(time.monotonic()<deadline and (not reset or datetime.now(MSK)<reset))
            check(calls<15 and left-calls>20)
            calls+=1
            payload=request('/v1/instruments/'+s+'@RTSX/bars?'+query,token)
            if payload is None:
                print('UNAVAILABLE',s)
                continue
            try:
                data[s]=parse(payload,s)
            except Exception:
                print('INVALID_SCHEMA',s)
    finally:
        print('BARS_ATTEMPTS',calls)
        print('STAT family hour trades none censored target stop mfe1 maxMFE minMAE gross cost30 cost50')
        print('Each block wins/mean/median/longestLoss/sum. CHECK matchedN matchedBreak matchedControl first9 last10 at 30bp')
        report(data)
    check(any(data.values()))

if __name__=='__main__':
    if sys.argv[1:]==['test']:
        test()
    elif sys.argv[1:]==['sample']:
        try: run()
        except Exception:
            print('STOP')
            sys.exit(1)
