"""Public issuer filings only. No fallback to unverified TLS."""
import argparse
import hashlib
import re
import time
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from .public_ingest import MAX, NoRedirect, canonical, extract, require
from .forecast_registry import atomic_new, parse_clock, strict_json, digest

URLS = {
    "fy": "https://www.e-disclosure.ru/portal/event.aspx?eventid=vPzcbRgWtEuiZdbBpLpPAg-B-B",
    "sep": "https://e-disclosure.ru/portal/event.aspx?EventId=hMBdXAM3lEyQA6bf7CazAw-B-B",
    "oct": "https://www.e-disclosure.ru/portal/event.aspx?eventid=wmhgYaonPki6ALAZnYNibg-B-B",
    "nov": "https://www.e-disclosure.ru/portal/event.aspx?EventId=aUUX0NgN2kO3dBzbmoyLOw-B-B"
}
SPECS = {
    "fy": ("20.01.2026", "12 месяцев 2025", "декабрь", "1694.2", "125.9", "7.1"),
    "sep": ("09.10.2026", "девять месяцев 2026", "сентябрь", "1501.2", "168.5", "12.1"),
    "oct": ("11.11.2026", "десять месяцев 2026", "октябрь", "1669.7", "168.5", "12.6"),
    "nov": ("09.12.2026", "одиннадцать месяцев 2026", "ноябрь", "1836.6", "166.9", "12.2"),
}


def fetch(url):
    parts = urlsplit(url)
    if (url not in URLS.values() or parts.scheme != "https"
            or parts.netloc not in ("www.e-disclosure.ru", "e-disclosure.ru")):
        raise ValueError("origin")
    deadline = time.monotonic()+22
    with urllib.request.build_opener(NoRedirect()).open(url, timeout=10) as r:
        if r.geturl() != url or r.status != 200 or r.headers.get_content_type() != "text/html":
            raise ValueError("bad response")
        data = bytearray()
        while True:
            part = r.read1(65536)
            if len(data)+len(part) > MAX or time.monotonic() > deadline:
                raise ValueError("limit")
            if not part:
                return bytes(data)
            data.extend(part)


def parse(key, raw, observed):
    stamp, period, month, total, profit, yoy = SPECS[key]
    t = extract(raw, False).replace("ё","е")
    require(t, stamp+" 09:50", "пао сбербанк по рпбу за "+period+" года", "млрд руб", month)
    published = datetime.strptime(stamp,"%d.%m.%Y").date()
    if published >= parse_clock(observed).date():
        raise ValueError("unavailable publication")
    if key == "fy":
        require(t, "декабрь 2025 (без учета спод)", "12м 2025 (без учета спод)")
    pattern = r"чистая прибыль\s+(\d[\d ]*,\d) (\d+,\d) \d+,\d% (\d+,\d)%"
    matches = re.findall(pattern, t)
    if len(matches) != 1:
        raise ValueError("profit row")
    values = tuple(x.replace(" ","").replace(",",".") for x in matches[0])
    if values != (total, profit, yoy):
        raise ValueError("revision")
    return dict(ticker="SBER", basis="RAP_PAO_condensed", currency="RUB", unit="billion",
                published=str(published), period=period, month=month, ytd=total, profit=profit,
                yoy_pct=yoy, spod="excluded" if key == "fy" else "interim_not_year_end")


def inspect(key):
    row = dict(key=key, url=URLS[key], status="unavailable")
    try:
        raw = fetch(row["url"])
        row.update(size=len(raw), sha256=hashlib.sha256(raw).hexdigest(), status="parse_failed",
                   retrieved=datetime.now(timezone.utc).isoformat())
        row.update(facts=parse(key, raw, row["retrieved"]), status="validated")
    except Exception as exc:
        row.update(error=type(exc).__name__, code=getattr(exc,"code",None))
        if type(exc) is ValueError:
            row["check"] = str(exc)[:90]
    return row


def build(rows, cutoff):
    now = parse_clock(cutoff)
    if now.date().isoformat() != "2026-12-26":
        raise ValueError("closed vintage")
    data = {}
    for r in rows:
        k = r["key"]
        if (k in data or r["url"] != URLS[k] or r["status"] != "validated"
                or not 0 <= (now-parse_clock(r["retrieved"])).total_seconds() <= 3600):
            raise ValueError("invalid source")
        f = r["facts"]
        if (f["basis"], f["currency"], f["unit"], f["ticker"]) != ("RAP_PAO_condensed","RUB","billion","SBER"):
            raise ValueError("wrong basis")
        if (f["period"], f["month"], f["ytd"], f["profit"], f["yoy_pct"]) != SPECS[k][1:]:
            raise ValueError("wrong series")
        data[k] = f
    if data.keys() != SPECS.keys() or data["fy"]["spod"] != "excluded":
        raise ValueError("coverage")
    months = [data[k] for k in ("sep","oct","nov")]
    growth = median(D(m["yoy_pct"]) for m in months)/100
    seasonal = D(data["fy"]["profit"])
    recent = median(D(m["profit"]) for m in months)
    ytd = D(data["nov"]["ytd"])
    dec = dict(base=seasonal*(1+growth), seasonal=seasonal, recent=recent,
               stress=seasonal*(1-growth), high=recent)
    return dict(asof=cutoff, sources=rows, consensus=None, trading=False, unit="RUB billion",
                assumption="Conditional on comparable condensed PAO RAP excluding year-end subsequent events",
                method="seasonal times median Sep-Nov YoY; reverse growth stress, recent median high",
                december_nowcast={k:str(v) for k,v in dec.items()},
                FY_nowcast={k:str(v+ytd) for k,v in dec.items()})


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    rows = [inspect(k) for k in URLS]
    for row in rows:
        print(row)
    atomic_new(args.output, rows)
    if all(r["status"] == "validated" for r in rows):
        record = build(rows, datetime.now(timezone.utc).isoformat())
        print("canonical", canonical(record))
        print("bytes", len(canonical(record).encode()), digest(record))


if __name__ == "__main__":
    main()
