"""Public annual IFRS observations. No inferred publication dates or group valuations."""
import argparse
import re
from pathlib import Path
import requests

from .disclosure import Cache, EM, clean, numeric, roster, table_rows


def directory(html):
    # Ticker keys in the rendered public directory must match actual page links.
    links=set(re.findall(r'<a href="/([a-z0-9_]+)"',html))
    pairs=re.findall(r'"li","([A-Z0-9]+)",\{[^}]{0,250}?"href":"/([a-z0-9_]+)"',html.replace(r'\"','"'))
    result={}
    for symbol,path in pairs:
        if path in links:
            if result.setdefault(symbol,path)!=path:
                raise ValueError("ambiguous company")
    if not result:
        raise ValueError("directory changed")
    return result


def parse_em(html,ticker):
    h=re.findall(r"<h1\b[^>]*>(.*?)</h1>",html,re.S)
    if len(h)!=1 or not clean(h[0]).endswith("("+ticker+")"):
        raise ValueError("ticker mismatch")
    tables=[t for t in re.findall(r"<table\b[^>]*>(.*?)</table>",html,re.S)
            if clean(t).startswith(("Финансовая отчетность по МСФО (в млн. рублей)",
                                    "Финансовая отчетность по МСФО (в млн. российских рублей)"))]
    if len(tables)!=1:
        raise ValueError("unverified IFRS header or unit")
    header,*body=table_rows(tables[0])
    years=[int(clean(c)) for c in header if re.fullmatch("20[0-9]{2}",clean(c))]
    if not years or years!=sorted(set(years),reverse=True) or len(header)!=len(years)+1:
        raise ValueError("ambiguous years")
    output={yr:{} for yr in years}
    names={"Операционный денежный поток":"cfo","Свободный денежный поток":"reported_fcf",
           "Инвестиционный денежный поток":"investing","Финансовый денежный поток":"financing",
           "Выручка":"revenue"}
    seen=set()
    for row in body:
        name=clean(row[0]) if row else ""
        if name not in names:
            continue
        if name in seen or len(row)!=len(header):
            raise ValueError("ambiguous metric")
        seen.add(name)
        for yr,cell in zip(years,row[1:]):
            v=numeric(clean(cell))
            if v is not None:
                output[yr][names[name]]=dict(value=str(v),scale=6,currency="RUB",unit="млн руб",
                                             method="Investemika / "+name)
    return output


def fetch_secondary(cache,tickers):
    if not 1<=len(tickers)<=30 or not set(tickers)<=roster().keys():
        raise ValueError("outside bounded inventory")
    paths=directory(cache.read(EM)[0].decode())
    for ticker in tickers:
        if ticker not in paths:
            continue
        try:
            print(ticker,sorted(parse_em(cache.read(EM+paths[ticker])[0].decode(),ticker)),flush=True)
        except (ValueError,RuntimeError,requests.RequestException) as exc:
            print(ticker,type(exc).__name__,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,required=True)
    parser.add_argument("tickers",nargs="+")
    args=parser.parse_args()
    fetch_secondary(Cache(args.cache),args.tickers)
