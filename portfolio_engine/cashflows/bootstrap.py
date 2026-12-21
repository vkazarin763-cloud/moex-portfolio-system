"""One-off issuer inventory, independent of weekly monitoring."""
import argparse
import json
from pathlib import Path
from .annual import ERRORS, reason
from .disclosure import Cache, IF, parse_if, roster


def inventory(cache,year,out):
    groups=roster()
    symbols=sorted({min(g["tickers"]) for g in groups.values()})
    for ticker in symbols:
        group=groups[ticker]
        item=dict(issuer=group["issuer_key"],ticker=ticker,related=group["tickers"],eligible=False)
        try:
            raw,item["source"]=cache.read(IF+f"{ticker.lower()}/reports/msfo/{year}")
            item["years"]=parse_if(raw.decode(),ticker,"msfo",year)
        except ERRORS as exc:
            item["blocked"]=reason(exc)
        print(json.dumps(item,ensure_ascii=False),file=out,flush=True)
        if cache.disabled:
            raise SystemExit("host deferred")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--year",required=True,type=int)
    p.add_argument("--cache",required=True,type=Path)
    p.add_argument("--output",required=True,type=Path)
    args=p.parse_args()
    with args.output.open("x") as out:
        inventory(Cache(args.cache),args.year,out)
