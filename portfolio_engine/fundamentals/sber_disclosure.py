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


PDF = "https://www.sberbank.com/common/img/uploaded/files/info/2026_rsbu/year/ras_for_11months2026_hue38jri_ru.pdf"
ROOT = Path(__file__).resolve().parents[2]/"research/forward"


def pdf_status():
    # Availability only. A financial statement cannot silently replace a condensed release.
    try:
        with urllib.request.build_opener(NoRedirect()).open(PDF, timeout=10) as r:
            if r.status == 200 and r.geturl() == PDF and r.read(5) == b"%PDF-":
                return "pdf_header_only"
            return "unexpected_response"
    except OSError as exc:
        return type(getattr(exc, "reason", exc)).__name__


PIN = "1d44719b8c8deef5fdbd3ffd4611cf63867803ba2eced478af31e1f8a03cf85a"


def reviewed():
    rows = []
    for item in strict_json((ROOT/"sber-excerpts.json").read_bytes()):
        k = item["key"]
        raw = " ".join(item[field] for field in ("published","basis","columns","unit","profit")).encode()
        rows.append(dict(key=k, url=item["url"], retrieved=item["observed"],
                         status="validated", excerpt_sha256=hashlib.sha256(raw).hexdigest(),
                         facts=parse(k, raw, item["observed"])))
    record = build(rows, "2026-12-26T09:19:40Z")
    result = dict(record, provenance="reviewed_public_web_excerpts_only", raw_original_verified=False)

    if digest(result) != PIN:
        raise ValueError("modified nowcast")
    return result


def score(info, raw, now):
    """Conditional on the same condensed basis. Never infer missing December profit."""
    from .forecast_registry import explicit_decimal
    m = reviewed()
    url = urlsplit(info["url"])
    when = parse_clock(info["published"])
    if (url.scheme != "https" or url.netloc not in ("www.e-disclosure.ru","e-disclosure.ru")
            or url.path != "/portal/event.aspx" or not re.fullmatch(r"eventid=[a-z0-9-]+",url.query,re.I)
            or url.query.lower() in [urlsplit(u).query.lower() for u in URLS.values()]
            or not datetime(2027,1,1,tzinfo=timezone.utc) <= when <= parse_clock(info["observed"]) <= now
            or info["first_release"] is not True or info["same_basis"] is not True
            or info["pin"] != PIN or hashlib.sha256(raw).hexdigest() != info["sha256"]):
        raise ValueError("unverified actual")
    t = extract(raw, False).replace("ё","е")
    require(t, when.strftime("%d.%m.%Y"), "пао сбербанк по рпбу за 12 месяцев 2026 года",
            "12м 2026 (без учета спод)", "декабрь 2026 (без учета спод)", "млрд руб")
    match, = re.findall(r"чистая прибыль\s+(-?\d[\d ]*,\d) (-?\d+,\d) ", t)
    annual, dec = [D(explicit_decimal(v.replace(" ","").replace(",","."))) for v in match]
    if abs(annual-dec-D("1836.6")) > D("0.1"):
        raise ValueError("reconcile year to date")
    def errors(k, actual):
        return {name:str(abs(actual-D(m[k][name]))) for name in ("base","seasonal","recent")}
    return dict(source=info, observed_at=now.isoformat(), december=str(dec), annual=str(annual),
                december_errors=errors("december_nowcast",dec), annual_errors=errors("FY_nowcast",annual))


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("output", type=Path)
    cli.add_argument("--offline", action="store_true")
    cli.add_argument("--actual", type=Path)
    args = cli.parse_args()
    if args.actual:
        info = strict_json(args.actual.read_bytes())
        path = args.actual.with_suffix(".source")
        if path.stat().st_size > MAX:
            raise ValueError("oversize")
        atomic_new(args.output, score(info, path.read_bytes(), datetime.now(timezone.utc)))
        return
    model = reviewed()
    print("excerpt model", digest(model), model["december_nowcast"], model["FY_nowcast"])
    if args.offline:
        atomic_new(args.output, model)
        return
    rows = [inspect(k) for k in URLS]
    for row in rows:
        print(row)
    pdf = pdf_status()
    print("PDF", pdf)
    atomic_new(args.output, dict(documents=rows, pdf_header_check=pdf,
                                 original_documents_validated=sum(r["status"]=="validated" for r in rows)))


if __name__ == "__main__":
    main()
