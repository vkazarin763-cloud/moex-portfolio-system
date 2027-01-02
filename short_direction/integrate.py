"""Pinned archive -> private coverage register + aggregate stdout."""
from pathlib import Path
import argparse,os,zipfile,sys,json
from hashlib import sha256
from model import baseline,require,stamp
from adapter import classify,decode
from audit import audit

CHECKPOINT=Path(__file__).resolve().parents[1]/"portfolio_engine/data/public_research_checkpoint_2026_12_20.json"
PAGE_PIN="74bdd36fb7acf48edae3d812e513d147f6623ca50d29b6d9db07aae2facd6c23"
ZIP_PIN="b33d0c24e6b2ded14301162cfa8137c019cb010108c52eb7b4746adfc8d08c00"

def register(path,pages,raw=None,pin=None,cut=None):
    require(sha256(pages).hexdigest()==PAGE_PIN)
    ledger=json.loads(pages)
    links={(v["ticker"],v["pdf_sha256"],v["source_url"]):v for v in ledger["rows"]}
    cp=json.loads(CHECKPOINT.read_bytes())["identity"]
    issuers={i["issuer_key"]:i["tickers"] for i in cp["issuer_groups"]}
    instruments={i["secid"]:i["isin"] for i in cp["instruments"] if i["boardid"]=="TQBR"}
    with open(path,"rb") as f:
        require(sha256(f.read()).hexdigest()==ZIP_PIN)
        with zipfile.ZipFile(f) as z:
            def read(name):
                return json.loads(z.read(name+".json"))
            screen=read("finam-preliminary-screen")["rows"]
            reports=read("report")["issuers"]
            pairs={x["issuer_key"]:x for x in read("analyst-coverage")["rows"]}
            archived=read("experimental-preflight")["observed_at"]
    cut=cut or archived
    require(stamp(cut)>=stamp(archived))
    evidence=decode(raw,pin,cut) if raw is not None else {}
    require(set(evidence)<=set(issuers))
    rows=[]
    for m in screen:
        k=m["issuer_key"]
        t=m.get("ticker")
        tickers=issuers[k]
        report=reports[k]
        require(set(report["tickers"])==set(tickers))
        eligible_identity=len(tickers)==1 and t in tickers
        b=baseline(m)
        cohort=("loss" if (m.get("metrics",{}).get("net_income") or 0)<0 else
                "short" if b=="SHORT_RESEARCH" else "long" if b=="LONG_RESEARCH" else "other")
        docs=[]
        for d in report["documents"]:
            src=d.get("source") or {}
            link=links.get((t,d.get("pdf"),src.get("url")))
            docs.append(dict(key=d["key"],pdf_sha256=d.get("pdf"),url=src.get("url"),
                source_sha256=src.get("sha256"),original_publication=None,retrieved=src.get("retrieved_at"),
                year=d.get("year"),months=d.get("months"),normalized=d.get("normalized"),
                replay=d.get("archive_status"),issues=d.get("issues"),scope_verified=d.get("perimeter_verified") is True,
                historical_page=link if link and stamp(ledger["observed_at"])<=stamp(cut) else None))
        periods={(d["year"],d["months"]) for d in docs if d["normalized"] and d["replay"]=="reproduced"}
        year_pairs=sorted((y,m) for y,m in periods if (y-1,m) in periods)
        row=dict(screen_path="finam-preliminary-screen.json",report_path="report.json#issuers/"+k,
                 ttm_count=len(report.get("ttm",[])),reproduced_same_duration=year_pairs,
                 cohort=cohort,issuer_key=k,ticker=t,isin=instruments.get(t) if eligible_identity else None,
                 listings=[dict(ticker=a,isin=instruments.get(a)) for a in tickers],
                 share_class=None,sector=m.get("sector"),gics=m.get("gics"),documents=docs,
                 filing_pair=pairs.get(k,{}).get("filing"),screen_flags=m["reasons"],baseline=b)
        e=evidence.get(k,{})
        row["review"]=classify(row,e,cut)
        if "identity_or_membership_unverified" not in row["review"]["reasons"]:
            row["share_class"]=e["identity"]["share_class"]
            row["evidence_pointer"]=dict(sha256=pin,key=k)
        row["missing"]=[]
        if not row["share_class"]:
            row["missing"].append("independent_class_and_historical_membership")
        if not e.get("filing"):
            row["missing"].extend(["original_publication_and_known_time","reviewed_scope_and_metric_changes"])
        if not e.get("panel"):
            row["missing"].extend(["stock_total_return","MCFTR","sector_total_return","session_calendar","actions"])
        rows.append(row)
    require(len(rows)==len(set(r["issuer_key"] for r in rows))==217)
    from filing_sample import attach
    attach(rows,archived)
    from interim import attach_interim
    attach_interim(rows,cut)
    return dict(schema="short-coverage/1",archive_sha256=ZIP_PIN,baseline_as_of=archived,
                cutoff=cut,research_only=True,trading_enabled=False,rows=rows)

def summary(result):
    print("GROUP cohort n ISIN docs normalized reproduced scope pairs pages F W both candidates")
    for cohort in ("loss","short","long","other"):
        rows=[r for r in result["rows"] if r["cohort"]==cohort]
        def count(key,expected):
            return sum(any(expected(d.get(key)) for d in r["documents"]) for r in rows)
        print("DEPTH",cohort,"ttm",sum(r["ttm_count"]>0 for r in rows),
              "year_pairs",sum(bool(r["reproduced_same_duration"]) for r in rows),
              "class",sum(bool(r["share_class"]) for r in rows),
              "unknown",sum(r["review"]["status"]=="UNKNOWN" for r in rows))
        print("GROUP",cohort,len(rows),sum(bool(r["isin"]) for r in rows),count("pdf_sha256",bool),
              count("normalized",bool),count("replay",lambda x:x=="reproduced"),count("scope_verified",bool),
              sum(bool(r["filing_pair"]) for r in rows),count("historical_page",bool),
              *(sum(r["review"][k] is not None for r in rows) for k in ("financial","weak","combined")),
              sum(r["review"]["status"]=="SHORT_RESEARCH" for r in rows))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("archive")
    p.add_argument("pages",type=Path)
    p.add_argument("--package",type=Path)
    p.add_argument("--pin")
    p.add_argument("--cutoff")
    p.add_argument("--private",type=Path)
    args=p.parse_args()
    audit(args.archive)
    result=register(args.archive,args.pages.read_bytes(),args.package.read_bytes() if args.package else None,args.pin,args.cutoff)
    summary(result)
    for row in result["rows"]:
        note=row.get("interim_trace")
        if note:
            print("INTERIM",row["ticker"],row["gics"],note.get("hits"),note["financial"],row["review"]["status"])
    from filing_sample import trace_summary
    trace_summary(result["rows"])
    if args.private:
        parent=args.private.parent
        require(parent.stat().st_uid==os.getuid() and not parent.stat().st_mode & 0o077 and not parent.is_symlink())
        with os.fdopen(os.open(args.private,os.O_WRONLY|os.O_EXCL|os.O_CREAT|os.O_NOFOLLOW,0o600),"w") as f:
            json.dump(result,f,allow_nan=False)

if __name__=="__main__":
    try:
        main()
    except Exception as e:
        import traceback
        print("BLOCKED",type(e).__name__,traceback.extract_tb(e.__traceback__)[-1].lineno)
        sys.exit(1)
