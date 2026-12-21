"""Public annual evidence. Never imported by portfolio decisions."""
import argparse
import csv
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import re
from subprocess import SubprocessError
from zipfile import BadZipFile

import requests

from .disclosure import Cache, EM, IF, clean, parse_if, roster
from .secondary import directory, parse_em
from .statements import ifrs, pdf_pages, ras

ERRORS=(ValueError, RuntimeError, OSError, BadZipFile, SubprocessError, requests.RequestException)


def reason(exc):
    if type(exc) in (RuntimeError, ValueError) and len(str(exc))<70:
        return str(exc)
    return type(exc).__name__


def compare(a,b):
    if not a or not b or a["currency"]!=b["currency"]:
        return "unavailable"
    def interval(metric):
        value=Decimal(metric["value"])
        return value.scaleb(metric["scale"]),Decimal("0.5").scaleb(value.as_tuple().exponent+metric["scale"])
    x,dx=interval(a)
    y,dy=interval(b)
    return "within_rounding" if abs(x-y)<=dx+dy else "conflict"


def reconcile(primary,history):
    if not history or not history["cfo_4100"] or not history["signed_4221"]:
        return "unavailable"
    if history["unit"]!="thousand RUB" or history["basis"]!="RAS_legal_entity":
        return "unsupported"
    return "match" if all(Decimal(history[col])*1000==primary[key]*10**primary["scale"]
                          for key,col in (("4100","cfo_4100"),("4221","signed_4221"))) else "conflict"


def collect(cache,ticker,group,year,standard,paths,history):
    record=dict(ticker=ticker,issuer=group["issuer_key"],related_tickers=group["tickers"],
                standard=standard,scope="group_candidate" if standard=="msfo" else "legal_entity",
                period_start=f"{year}-01-01",period_end=f"{year}-12-31",published_at=None,eligible=False)
    if standard=="msfo" and ticker in paths:
        try:
            raw,record["em_source"]=cache.read(EM+paths[ticker])
            record["em"]=parse_em(raw.decode(),ticker).get(year,{})
        except ERRORS as exc:
            record["em_error"]=reason(exc)
    try:
        raw,record["table_source"]=cache.read(IF+f"{ticker.lower()}/reports/{standard}/{year}")
        html=raw.decode()
        table=parse_if(html,ticker,standard,year)[0]
        record.update(table)
        if standard=="msfo":
            em=record.get("em",{})
            record["provider_comparison"]={k:compare(table["metrics"].get(k),em.get(k))
                                           for k in ("cfo","reported_fcf")}
        if not table["document"]:
            raise ValueError("no linked document")
        raw,record["archive"]=cache.read(table["document"])
        record["pdf_sha256"],pages=pdf_pages(raw)
        if not any(p.strip() for p in pages):
            raise ValueError("no text layer")
        if standard=="msfo":
            titles=re.findall(r"<h1\b[^>]*>.*?</h1>",html,re.S)
            if len(titles)!=1 or not re.search(r" \("+re.escape(ticker)+r"[,)]",clean(titles[0])):
                raise ValueError("title mismatch")
            record["group_name"]=clean(titles[0]).split(" (")[0]
            primary=ifrs(pages,record["group_name"],year)
            cfo=dict(value=str(primary["cfo"]),scale=primary["scale"],currency=primary["currency"])
            record["cfo_vs_pdf"]={k:compare(cfo,record.get(k,{}).get("cfo")) for k in ("metrics","em")}
            record["mapping"]="checkpoint ticker + provider title + PDF name, perimeter unverified"
        else:
            primary=ras(pages,group["issuer_key"].removeprefix("INN:"),year)
            hist=history.get((group["issuer_key"],record["period_start"],record["period_end"]))
            record["rfsd"]=reconcile(primary,hist)
            record["rfsd_status"]=hist["status"] if hist else None
        record["primary"]=primary
    except ERRORS as exc:
        record["blocked"]=reason(exc)
    return record


def rotation(groups,day):
    # One ticker per issuer, five issuers per week, independent of ISO year rollover.
    symbols=sorted({sorted(g["tickers"])[0] for g in groups.values()})
    start=5*((day.toordinal()-1)//7)
    return [symbols[(start+i)%len(symbols)] for i in range(min(5,len(symbols)))]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--offline",action="store_true")
    parser.add_argument("--year",type=int)
    parser.add_argument("--weekly",action="store_true")
    parser.add_argument("tickers",nargs="*")
    args=parser.parse_args()
    today=datetime.now(timezone.utc).date()
    groups=roster()
    if args.weekly and not args.year and not args.tickers:
        args.year=today.year-(2 if today.month<5 else 1)
        args.tickers=rotation(groups,today)
    elif args.weekly or not args.year or not 2000<=args.year<today.year:
        parser.error("select weekly or closed year and symbols")
    if not 1<=len(args.tickers)<=40 or len(set(args.tickers))!=len(args.tickers) or set(args.tickers)-groups.keys():
        parser.error("invalid batch")
    cache=Cache(args.cache,args.offline)
    with (Path(__file__).resolve().parents[2]/"docs/portfolio/data/cashflow.csv").open() as f:
        history={(r["issuer"],r["from"],r["to"]):r for r in csv.DictReader(f)}
    report={"year":args.year,"records":[]}
    try:
        raw,report["directory"]=cache.read(EM)
        paths=directory(raw.decode())
    except ERRORS as exc:
        report["directory_error"]=reason(exc)
        paths={}
    for t in args.tickers:
        for std in ("msfo","rsbu"):
            row=collect(cache,t,groups[t],args.year,std,paths,history)
            report["records"].append(row)
            print(t,std,row.get("blocked","extracted"),flush=True)
            args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    if not any(r.get("metrics") or r.get("em") for r in report["records"]):
        raise SystemExit("no annual observations")


if __name__=="__main__":
    main()
