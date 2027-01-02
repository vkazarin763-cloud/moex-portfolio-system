"""January 4, 2027: read-only diagnostics. Never publishes identifiers."""
from pathlib import Path
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
import route
from route import d,MSK,require
p=d.p

def history():
    paper=route.restore()
    watch={}
    h=d.evidence(watch)
    subset={k:v for k,v in watch.items() if v=="diagnostic_analysis"}
    require(len(paper["book"]["positions"])==41 and h["screened"]==62 and h["long_watch"]==41,"archive")
    require(len(subset)==len({t for _,t in subset})==7,"queue")
    meta,=d.read(d.PINS[0],["experimental-instrument-probe.json"])
    def priority(key):
        hit,=[v for v in meta["rows"] if v["ticker"]==key[1]]
        return not (hit.get("lot_match") is True and re.fullmatch("[1-9][0-9]{0,8}",str(hit.get("trade_lot_size"))) and int(hit["trade_lot_size"])>1),key
    subset={k:subset[k] for k in sorted(subset,key=priority)}
    return subset,meta,dict(positions=41,screened=62,long_watch=41,asof=h["asof"],
                       stages=h["filing_queue"],selected=len(subset),fresh=h["screened"]-h["no_quote_pass"])


from datetime import datetime
from decimal import Decimal
from http.client import HTTPSConnection
from urllib.parse import quote,urlencode
import os,re,time
import news_quota as quota

METHODS=(("AssetsService.getAsset","AssetsService.GetAsset"),
         ("AssetsService.getAssetParams","AssetsService.GetAssetParams"),
         ("MarketDataService.lastQuote","MarketDataService.LastQuote"))

def positive(x):
    if isinstance(x,dict):
        x=x["value"]
    require(type(x) in (str,int) and re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,12})?",str(x)),"numeric")
    v=Decimal(x)
    require(v>0,"positive")
    return v

def units(lots,lot):
    require(type(lots) is int and lots>0 and type(lot) is int and lot>0,"lot")
    return lots*lot

def params(asset,a,t,isin,account):
    require((asset["ticker"],asset["mic"],asset["board"],asset["type"],asset["quote_currency"],asset["isin"])
            ==(t,"MISX","TQBR","EQUITIES","RUB",isin),"identity")
    require(a["account_id"]==account and a["symbol"]==t+"@MISX","binding")
    require(type(a["trade_lot_size"]) is str and re.fullmatch("[1-9][0-9]{0,8}",a["trade_lot_size"]),"lot")
    lot=int(a["trade_lot_size"])
    require(positive(asset["lot_size"])==lot,"lot mismatch")
    long=a["longable"]
    require(type(a["is_tradable"]) is bool and type(long["halted_days"]) is int and long["halted_days"]>=0
            and long["value"] in ("AVAILABLE","NOT_AVAILABLE","ACCOUNT_NOT_APPROVED"),"availability")
    return lot,a["is_tradable"] and long["value"]=="AVAILABLE" and long["halted_days"]==0

def two_sided(body,t,now):
    q=body["quote"]
    require(body["symbol"]==q["symbol"]==t+"@MISX" and q["is_data_snapshot"] is False,"snapshot")
    times=[p.stamp(q[k]) for k in ("timestamp","bid_time","ask_time")]
    require(all(0<=(now-x).total_seconds()<=120 for x in times) and
            (max(times)-min(times)).total_seconds()<=10,"quote time")
    bid,ask=positive(q["bid"]),positive(q["ask"])
    require(bid<ask<=bid*Decimal("1.005"),"spread")
    positive(q["bid_size"])
    positive(q["ask_size"])

def archive():
    subset,meta,summary=history()
    available=0
    for _,t in subset:
        m,=[m for m in meta["rows"] if m["ticker"]==t]
        try:
            n=positive(m["trade_lot_size"])
            if m["lot_match"] is True and n==int(n) and n>1 and units(2,int(n))==2*n:
                available+=1
        except (KeyError,ValueError,TypeError):
            pass
    # Pinned historical producer; never used for a current observation.
    run=53124088767
    r=d.w.api(f"runs/{run}")
    a=p.artifact(r,d.w.api(f"runs/{run}/artifacts?per_page=100"))
    require(a["id"]==18395258505 and a["digest"]=="sha256:dd859a9047dc42ddf9bac6dedf0f8ffdeb416a72915676609291b43655d5c56c","producer")
    _,packet=p.unpack(p.github(f"actions/artifacts/{a['id']}/zip"),a["digest"])
    seen=p.stamp(packet["observed_at"])
    p.select(dict(total_count=1,workflow_runs=[r]),p.stamp(r["updated_at"]))
    p.validate(packet,seen,*p.reference())
    listing=packet["sources"]["listing"]
    summary.update(producer_asof=seen.isoformat(),producer_groups=len(packet["rows"]),
                   oldest=p.oldest(r,packet).isoformat(),reconcile=listing["universe_requires_reconciliation"],
                   changes=[len(listing[k]) for k in ("added","removed","changed_identity_or_listing")])
    try:
        summary["verified_mapping"]=len(mapping(packet,subset))
    except Exception:
        summary["verified_mapping"]=None
    return dict(summary,historical_multi_lot_checks=available,status="history_only")

def source(now):
    watch,_,_=history()
    end,run,artifact,_,packet=p.verified()
    require(now<=end and d.slot(now)==d.slot(end),"late")
    require(p.oldest(run,packet)+d.w.AGE>=d.slot(now)[1]+40*d.MIN,"expired")
    return mapping(packet,watch),(run,artifact)

def mapping(packet,watch):
    listing=packet["sources"]["listing"]
    # The producer returns explicit deltas from the pinned checkpoint.
    # Restrict this diagnostic to unaffected securities; never authorize universe admission.
    removed=listing["removed"]
    changed=listing["changed_identity_or_listing"]
    require(listing["added"]==[] and isinstance(removed,list) and isinstance(changed,list)
            and listing["universe_requires_reconciliation"] is bool(removed or changed),"listing")
    cp=json.loads(Path("pinned/portfolio_engine/data/public_research_checkpoint_2026_12_20.json").read_bytes())
    items=cp["identity"]["instruments"]
    universe={i["secid"] for i in items}
    excluded=set(removed+changed)
    require(len(universe)==len(items) and len(excluded)==len(removed)+len(changed)
            and excluded<=universe and listing["shares"]==len(items)-len(removed)
            and listing["unchanged"]==len(items)-len(excluded),"listing")
    identities={}
    for issuer,t in watch:
        row,=[r for r in packet["rows"] if r["issuer_key"]==issuer]
        require(t not in excluded and t in row["tickers"] and t in packet["sources"]["news"]["coverage"],"mapping")
        i,=[i for i in items if i["secid"]==t]
        require(i["boardid"]=="TQBR" and i["listlevel"] in (1,2,3) and
                re.fullmatch("[A-Z]{2}[A-Z0-9]{9}[0-9]",i["isin"]) and re.fullmatch("[A-Z0-9]{2,12}",t),"identity")
        identities[t]=i["isin"]
    require(len(set(identities.values()))==7,"duplicate")
    return identities

def claim(slot):
    root=Path.home()/".portfolio-jan4-market"
    root.mkdir(mode=0o700,exist_ok=True)
    st=root.lstat()
    require(root.is_dir() and not root.is_symlink() and st.st_uid==os.getuid() and not st.st_mode&0o077,"private")
    fd=os.open(root/slot,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    os.close(fd)
    fd=os.open(root,os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)

def wire(path,token,secret):
    # Same REST paths as FinamReadOnlyClient. No redirecting session or /details.
    require(path in ("/v1/sessions","/v1/usage") or re.fullmatch(
        r"/v1/(?:assets/[A-Z0-9]{2,12}%40MISX(?:/params)?\?account_id=[A-Za-z0-9%+_.~-]+|instruments/[A-Z0-9]{2,12}%40MISX/quotes/latest)",path),"endpoint")
    c=HTTPSConnection("api.finam.ru",timeout=5)
    try:
        if token is None:
            require(path=="/v1/sessions","auth")
            c.request("POST",path,json.dumps({"secret":secret}),{"Content-Type":"application/json"})
        else:
            c.request("GET",path,headers={"Authorization":"Bearer "+token})
        with c.getresponse() as r:
            require(r.status==200,"http")
            b=r.read(262145)
            require(len(b)<=262144,"size")
            return json.loads(b,object_pairs_hook=p.unique)
    finally:
        c.close()

def configured():
    return os.environ["FINAM_ACCOUNT_ID"],os.environ["FINAM_API_SECRET"].strip()

def execute(mode,clock,send=wire,credentials=configured):
    report=dict(status="blocked",admissions=0,ai_calls=0,ledger="untouched",calls=0,
                nonqualified="unknown",lot_probe=False,account_long=0,quotes=0)
    stage="mode"
    try:
        require(mode=="jan4-read-only","mode")
        stage="calendar"
        now=clock()
        slot=d.slot(now)
        require(now.astimezone(MSK).date().isoformat()=="2027-01-04" and slot and d.w.classify(now)=="OPEN","calendar")
        stage="history_or_source"
        ids,receipt=source(now)
        report["listing_matches"]=len(ids)
        report["listing_scope"]="unchanged_subset_only"
        require(len(ids)==7,"size")
        stage="credentials"
        account,secret=credentials()
        require(account.strip()==account and account and secret,"configuration")
        stage="duplicate_or_superseded"
        require(p.newest(clock())==receipt,"race")
        claim(slot[0])
        start=time.monotonic()
        reset=[]
        token=None
        def call(path):
            time.sleep(.45)
            t=clock()
            require(now<=t and d.slot(t)==slot and time.monotonic()-start<35 and
                    all(t<r for r in reset) and report["calls"]<23,"window")
            report["calls"]+=1
            return send(path,token,secret if token is None else None)
        stage="auth"
        token=call("/v1/sessions")["token"]
        require(re.fullmatch("[a-zA-Z0-9._~-]{1,8192}",token),"token")
        stage="usage"
        usage=call("/v1/usage")
        for names in METHODS:
            _,left,end=quota.quota(usage,clock(),names)
            require(left>=27,"reserve")
            if end: reset.append(end)
        def inspect(t):
            symbol=quote(t+"@MISX",safe="")
            base="/v1/assets/"+symbol
            query="?"+urlencode({"account_id":account})
            asset=call(base+query)
            detail=call(base+"/params"+query)
            lot,ok=params(asset,detail,t,ids[t],account)
            report["account_long"]+=int(ok)
            return lot
        lots={}
        stage="identity_lot_or_availability"
        for t in ids:
            lots[t]=inspect(t)
            if lots[t]>1:
                require(divmod(units(2,lots[t]),lots[t])==(2,0),"conversion")
                report["lot_probe"]=True
                break
        require(report["lot_probe"],"no multi lot")
        for t in sorted(ids.keys()-lots.keys()):
            inspect(t)
        stage="quote"
        samples={}
        for t in sorted(ids):
            samples[t]=call("/v1/instruments/"+quote(t+"@MISX",safe="")+"/quotes/latest")
            two_sided(samples[t],t,clock())
            report["quotes"]+=1
        stage="final_freshness"
        require(p.newest(clock())==receipt,"race")
        final=clock()
        require(d.slot(final)==slot and now<=final and time.monotonic()-start<35 and all(final<r for r in reset),"late")
        for t,q in samples.items():
            two_sided(q,t,final)
        report.update(status="market_observations_only",asof=final.isoformat())
    except Exception:
        report["reason"]=stage
    return report

if __name__=="__main__":
    try:
        mode,=sys.argv[1:]
        if mode=="history":
            out=archive()
        else:
            require(not os.getenv("GITHUB_ACTIONS"),"local only")
            # Keep Finam configuration out of all child gh processes.
            private=(os.environ.pop("FINAM_ACCOUNT_ID",""),os.environ.pop("FINAM_API_SECRET","").strip())
            out=execute(mode,lambda:datetime.now(MSK),credentials=lambda:private)
        print("MARKET",json.dumps(out))
        sys.exit(2 if out["status"]=="blocked" else 0)
    except Exception:
        raise SystemExit("BLOCKED")
