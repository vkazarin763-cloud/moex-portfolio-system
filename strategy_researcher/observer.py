"""One bounded forward market-data cycle on the VPS; actual timestamps only."""
from datetime import datetime,date,time,timedelta,timezone
import argparse,json,os,re,subprocess,sys,urllib.request,urllib.error,shutil
from pathlib import Path
from .finam import Finam,MSK,DataError,parse_bars,parse_quote,NoRedirect
from .paper import Paper
from .screen import score,validate_panel

UNIVERSE=('SBER@MISX','GAZP@MISX','LKOH@MISX','ROSN@MISX','TATN@MISX','NVTK@MISX')
MANIFEST_URL='https://raw.githubusercontent.com/vkazarin763-cloud/moex-portfolio-system/research/strategy-researcher-v1/strategy_researcher/forward_manifest.json'
CALENDAR='/opt/moex/bin/arbitrage-calendar.py'

def now_utc():return datetime.now(timezone.utc)

def session(day,calendar=CALENDAR):
    value=subprocess.run(['/usr/bin/python3',calendar,day.isoformat()],check=True,capture_output=True,text=True,timeout=5).stdout.strip()
    if value=='CLOSED':return None
    a,b=value.split(); start=datetime.combine(day,time.fromisoformat(a),tzinfo=MSK); end=datetime.combine(day,time.fromisoformat(b),tzinfo=MSK)
    if end<=start or (end-start).total_seconds()<3600:raise ValueError('bad calendar window')
    return start.astimezone(timezone.utc),end.astimezone(timezone.utc)

def adjacent(day,step,n,calendar):
    found=0
    for _ in range(35):
        day+=timedelta(days=step); result=session(day,calendar)
        if result:
            found+=1
            if found==n:return day,result
    raise ValueError('calendar coverage incomplete')

def manifest():
    opener=urllib.request.build_opener(NoRedirect())
    with opener.open(MANIFEST_URL,timeout=8) as response:data=response.read(131073)
    if len(data)>131072:raise ValueError('manifest larger than allowed')
    return json.loads(data)

def quota_ok(quotas,method,needed):
    aliases={'last_quote':('last_quote','LastQuote','lastQuote'),'bars':('bars','Bars')}
    if not isinstance(quotas,dict) or type(needed) is not int or needed<0:
        return False
    keys=['MarketDataService.'+name for name in aliases.get(method,())]
    values=[quotas[key] for key in keys if key in quotas]
    return len(values)==1 and type(values[0]) is int and values[0]>=needed+20

def diagnostic(exc):
    if isinstance(exc,DataError): return str(exc)
    allowed={'wrong bar response','future candle','duplicate D1 session','prior session missing: exchange-day mapping unverified','wrong quote response','wrong quote instrument','missed observation window','invalid/thin/wide book','stale or future quote/side timestamp','invalid decimal wrapper','timestamp missing','timezone required','unaligned sessions; no price forward fill','insufficient history','window elapsed','not preregistered before prior session','missed entry window','observed before decision','missed exit window'}
    if isinstance(exc,ValueError) and str(exc) in allowed:return str(exc)
    return type(exc).__name__

def atomic(path,value):
    tmp=path.with_suffix('.tmp')
    with tmp.open('w') as f:json.dump(value,f,ensure_ascii=False,allow_nan=False);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)


def cycle(paper,day,window,previous,prior_open,calendar,client_factory,load_manifest=manifest,clock=now_utc):
    start,end=window; now=clock(); d=day.isoformat()
    result={'research_only':True,'trade_enabled':False,'day':d,'started_at':now.isoformat(),'status':'OUTSIDE_WINDOW','errors':{},'entries':0,'exits':0,'active_candidates':0,'valid_quotes':0,'valid_histories':0}
    active=paper.active()
    for t in active:
        if t['payload']['due']<d or (t['payload']['due']==d and now>=end):paper.unresolved(t,d,'missed exit window')
    if not start<=now<end:return result
    if not paper.claim(d,now):result['status']='ALREADY_CLAIMED';return result
    ids=[]
    try:ids=paper.ingest_manifest(load_manifest(),clock())
    except (ValueError,TypeError,KeyError,OSError) as exc:result['errors']['manifest']=type(exc).__name__
    eligible=paper.eligible(ids,prior_open);result['active_candidates']=len(eligible)
    due=[t for t in active if t['payload']['due']==d]
    try:
        client=client_factory();client.connect(); quotas=client.quota()
        result['market_data_quota']={k:v for k,v in sorted(quotas.items()) if re.fullmatch(r'MarketDataService\.[A-Za-z_]{1,60}',k)}
        if not quota_ok(quotas,'last_quote',len(due)+max(1,len(eligible))) or not quota_ok(quotas,'bars',len(UNIVERSE) if eligible else 1):raise DataError('reserve or unknown quota')
    except (DataError,ValueError,KeyError,TypeError) as exc:
        result['errors']['source']=diagnostic(exc)
        result['status']='DATA_UNAVAILABLE'
        for t in due:paper.unresolved(t,d,'data source unavailable')
        return result
    def get_quote(symbol):
        raw=client.quote(symbol);received=clock();q=parse_quote(raw,symbol,received,start,end);result['valid_quotes']+=1;return q
    for t in due:
        try:
            q=get_quote(t['symbol']);r=paper.close(t,d,q,clock(),window_start=start,window_end=end)
            if r:result['exits']+=1
        except (DataError,ValueError,KeyError,TypeError) as exc:
            paper.unresolved(t,d,'no valid timely exit quote');result['errors']['exit:'+t['symbol']]=diagnostic(exc)
    symbols=UNIVERSE if eligible else UNIVERSE[:1];panel={}
    try:
        for symbol in symbols:
            t=clock()
            if t>=end:raise ValueError('window elapsed')
            panel[symbol]=parse_bars(client.bars(symbol,t),symbol,previous.isoformat(),clock());result['valid_histories']+=1
        # All decisions require the same completed exchange-session labels.
        validate_panel(panel)
        if not eligible:
            get_quote(UNIVERSE[0]);result['status']='NO_CANDIDATES_DATA_PROBE_OK' if not result['errors'] else 'PARTIAL';return result
        max_lookback=max(h.lookback for h in eligible.values())
        if any(len(b)<=max_lookback for b in panel.values()):raise ValueError('insufficient history')
    except (DataError,ValueError,KeyError,TypeError) as exc:
        result['errors']['data']=diagnostic(exc)
        result['status']='DATA_UNAVAILABLE';return result
    busy={t['hypothesis'] for t in paper.active()}
    for id,h in sorted(eligible.items()):
        if id in busy or len(paper.active())>=5:continue
        picks=[(v,s) for s,bars in panel.items() if (v:=score(h,bars,len(bars)-1)) is not None]
        if not picks:continue
        decision=clock();symbol=sorted(picks,key=lambda x:(-x[0],x[1]))[0][1]
        try:
            due_day,_=adjacent(day,1,h.hold_sessions,calendar); q=get_quote(symbol)
            if paper.enter(id,symbol,d,due_day.isoformat(),q,decision,clock(),prior_open=prior_open,window_start=start,window_end=end):result['entries']+=1
        except (DataError,ValueError,KeyError,TypeError) as exc:result['errors']['entry:'+id[:12]]=diagnostic(exc)
    result['status']='OBSERVED' if not result['errors'] else 'PARTIAL'
    return result


def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--calendar',default=CALENDAR);args=p.parse_args()
    now=now_utc(); d=now.astimezone(MSK).date(); s=session(d,args.calendar)
    if s is None:return
    start=s[0]+timedelta(minutes=5); end=s[0]+timedelta(minutes=20)
    if now<start:return
    # State is independent from other VPS bots; disk guard before writing.
    args.root.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(args.root).free<1024**3:raise SystemExit('research observer disk guard')
    paper=Paper(args.root/'research.sqlite')
    if now>=end:
        for t in paper.active():
            if t['payload']['due']<=d.isoformat():paper.unresolved(t,d.isoformat(),'missed exit window')
        return
    try:
        prev,ps=adjacent(d,-1,1,args.calendar)
        result=cycle(paper,d,(start,end),prev,ps[0],args.calendar,lambda:Finam(os.environ.get('FINAM_API_SECRET','')))
        if result['status']=='ALREADY_CLAIMED':return
    except (ValueError,DataError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        result={'status':'BLOCKED','day':d.isoformat(),'error':type(exc).__name__,'research_only':True,'trade_enabled':False}
    result['saved_at']=now_utc().isoformat();result['paper']=paper.summary()
    atomic(args.root/'status.json',result)
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
