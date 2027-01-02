"""One Q4 2026 historical sample. No prices or provider payloads in output."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from statistics import median, mean
from http.client import HTTPSConnection
from urllib.parse import urlencode
import json, os, re, sys, time

MSK = timezone(timedelta(hours=3))
start = date(2026,10,1)
days = [start+timedelta(days=i) for i in range(91)]
days = [d for d in days if d.weekday()<5 and d!=date(2026,11,4)]
families = "MXI RTSM USDM EURM GOLDM SILVM PLTM PLDM CHMFM NOTKM PLZLM BRM NGM".split()
fixed = "MMH7 RMH7 UMH7 ERH7 GNH7 S1H7 LTH7 LDH7 CKH7 NVH7 PXH7 BMF7 NRF7".split()
# MOEX contract series tables: last circulation day, not delivery date.
# www.moex.com/ru/derivatives/futures-on-{indices/mmz6,indices/rmz6,
# currency/umh7,currency/erh7,commodity/{gnz6,s1z6,ltz6,ldz6,bmj5,nrz6},
# shares/{ckz6,nvz6,pxm6}}. Additional session www.moex.com/n105655.
chains = [[(s[:2]+"Z6","2026-12-18" if 4<=i<=7 else "2026-12-17"),(s,None)]
          for i,s in enumerate(fixed[:11])]
chains += [[("BMX6","2026-11-02"),("BMZ6","2026-12-01"),("BMF7","2027-01-04"),("BMG7",None)],
           [("NRV6","2026-10-28"),("NRX6","2026-11-25"),("NRZ6","2026-12-29"),("NRF7",None)]]
symbols = list(dict.fromkeys(fixed+[s for chain in chains for s,_ in chain]))

def front(i,d):
    for s,last in chains[i]:
        if not last or d < [x for x in days if x<date.fromisoformat(last)][-3]:
            return s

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
    check(payload.get("symbol")==s+"@RTSX")
    rows=payload.get("bars",[])
    check(isinstance(rows,list) and len(rows)<=100)
    out={}
    clocks=set()
    excluded=0
    for b in rows:
        t=instant(b['timestamp'])
        d=t.date()
        clocks.add(t.strftime('%H:%M:%S'))
        if d not in days:
            excluded+=1
            continue
        if d in out:
            out[d]="invalid"
            continue
        try:
            v=num(b["volume"])
            check(v>=0 and v==int(v))
            if not v:
                out[d]="zero"
                continue
            o,h,l,c=[num(b[k]) for k in ("open","high","low","close")]
            check(0<l<=min(o,c)<=max(o,c)<=h)
            out[d]=((h-l)*100/l,v,c)
        except (KeyError,ValueError,TypeError):
            out[d]="invalid"
    check(len(clocks)<=1)
    return out,next(iter(clocks),'-'),excluded

def report(data,i,mode):
    good=[]
    above=[]
    vols=[]
    changes=[]
    missing=zero=bad=0
    monthly=[]
    prev=None
    for month in (10,11,12):
        n=k=0
        for d in days:
            if d.month!=month:
                continue
            s=front(i,d) if mode=='roll' else fixed[i]
            item=data.get(s,{}).get(d)
            if not isinstance(item,tuple):
                zero+=item=='zero'
                bad+=item=='invalid'
                missing+=item is None
                prev=None
                continue
            r,v,c=item
            good.append(r)
            vols.append(v)
            above.append(r>3)
            n+=1
            k+=r>3
            if prev and prev[0]==s:
                changes.append(abs(c-prev[1])*100/prev[1]>3)
            prev=(s,c)
        monthly.append(f'{k}/{n}')
    def fmt(f,a):
        return format(f(a),'.3f') if a else '-'
    return [mode,families[i],len(good),sum(above),fmt(mean,[D(int(x))*100 for x in above]),
            fmt(median,good),fmt(mean,good),fmt(max,good),fmt(median,vols),zero,bad,missing,
            *monthly,f'{sum(changes)}/{len(changes)}']

def quota(rows):
    check(isinstance(rows,list))
    q,=[x for x in rows if x['name'] in ('MarketDataService.bars','MarketDataService.Bars')]
    for k in ('remaining','limit'):
        check(type(q[k]) in (str,int) and re.fullmatch('[0-9]{1,9}',str(q[k])))
    a,b=int(q['remaining']),int(q['limit'])
    check(b>=a>=len(symbols)+20)
    return a,b,instant(q['reset_time']) if 'reset_time' in q else None

def test():
    check(len(days)==64 and len(symbols)==30 and days[-1]==date(2026,12,30))
    check(front(0,date(2026,12,11))=='MMZ6' and front(0,date(2026,12,14))=='MMH7')
    check(front(11,date(2026,12,28))=='BMG7' and front(12,date(2026,12,23))=='NRZ6')
    def bar(d,h,v):
        return dict(timestamp=f'2026-12-{d:02d}T00:00:00Z',open='100',high=h,low='100',close='100',volume={'value':v})
    result,_,_=parse(dict(symbol='MMZ6@RTSX',bars=[bar(10,'103','1'),bar(11,'103.001','1'),
        bar(9,'101','0'),bar(8,'99','1'),bar(12,'120','3')]),'MMZ6')
    r=report({'MMZ6':result,'MMH7':{date(2026,12,14):(D(1),1,200)}},0,'roll')
    check(r[2:4]==[3,1] and r[9:12]==[1,1,59] and r[-1]=='0/1')
    q=dict(name='MarketDataService.bars',remaining='50',limit='200')
    check(quota([q])[:2]==(50,200))
    for x in [[],[q,q],[dict(q,remaining='49')],[dict(q,remaining=True)]]:
        try: quota(x)
        except ValueError: continue
        raise AssertionError()
    print('PASS calendar roll OHLC strict_threshold volume gaps same_contract quota')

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
            raw=r.read(1000001)
            check(len(raw)<=1000000)
            return json.loads(raw,parse_float=D)
    finally:
        conn.close()

def run():
    check(datetime.now(MSK).date()>days[-1] and len(symbols)<=40)
    token=request('/v1/sessions')['token']
    check(isinstance(token,str) and re.fullmatch('[A-Za-z0-9._~-]{1,8192}',token))
    deadline=time.monotonic()+55
    left,limit,reset=quota(request('/v1/usage',token)['quotas'])
    print('BARS_QUOTA',left,limit,'reset_present',bool(reset))
    query=urlencode({'timeframe':'TIME_FRAME_D','interval.start_time':'2026-09-30T21:00:00Z',
                     'interval.end_time':'2026-12-30T21:00:00Z'})
    data={}
    calls=0
    try:
        for s in symbols:
            time.sleep(0.55)
            check(time.monotonic()<deadline and (not reset or datetime.now(MSK)<reset))
            check(calls<40 and left-calls>20)
            calls+=1
            payload=request('/v1/instruments/'+s+'@RTSX/bars?'+query,token)
            if payload is None:
                print('UNAVAILABLE',s)
                continue
            try:
                values,clock,excluded=parse(payload,s)
                data[s]=values
                print('D1',s,clock,len(values),excluded)
            except Exception:
                print('INVALID_SCHEMA',s)
    finally:
        print('BARS_ATTEMPTS',calls,'EXPECTED',len(days))
        print('mode family valid hits pct median mean max median_volume zero invalid missing Oct Nov Dec absClose')
        for mode in ('roll','fixed'):
            for i in range(13):
                print('STAT',*report(data,i,mode))
    check(any(data.values()))

if __name__=='__main__':
    if sys.argv[1:]==['test']:
        test()
    elif sys.argv[1:]==['sample']:
        try: run()
        except Exception:
            print('STOP')
            sys.exit(1)
