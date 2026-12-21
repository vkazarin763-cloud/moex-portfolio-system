"""Latest completed-month World Bank commodity references; no trading or history fitting."""
import calendar
import hashlib
import io
import json
import math
import re
from datetime import datetime, timezone, date
from pathlib import Path
from urllib.parse import urljoin,urlsplit
from zipfile import ZipFile
import requests
from openpyxl import load_workbook

INDEX="https://www.worldbank.org/en/research/commodity-markets"
FALLBACK="https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/CMO-Historical-Data-Monthly.xlsx"
HOSTS={"www.worldbank.org","worldbank.org","thedocs.worldbank.org","pubdocs.worldbank.org"}
SERIES={
 "copper_price":({"copper"},{"$/mt","usd/mt"}),
 "nickel_price":({"nickel"},{"$/mt","usd/mt"}),
 "dap_price":({"dap"},{"$/mt","usd/mt"}),
 "urea_price":({"urea","urea, e. europe","urea (eastern europe)"},{"$/mt","usd/mt"}),
 "phosphate_rock_price":({"phosphate rock"},{"$/mt","usd/mt"}),
 "gas_europe_price":({"natural gas, europe","natural gas (europe)"},{"$/mmbtu","usd/mmbtu"}),
 "lng_japan_price":({"liquefied natural gas, japan","liquefied natural gas (japan)","lng, japan","natural gas, lng japan"},{"$/mmbtu","usd/mmbtu"}),
 "brent_price":({"crude oil, brent","crude oil (brent)"},{"$/bbl","usd/bbl"}),
}
def norm(v): return " ".join(str(v or "").casefold().strip().split())
def fetch(url,cap):
    with requests.Session() as s:
        for _ in range(4):
            p=urlsplit(url)
            if p.scheme!="https" or p.hostname not in HOSTS or p.username or p.password or p.port not in (443,None):
                raise ValueError("Non-allowlisted URL")
            with s.get(url,timeout=(8,20),stream=True,allow_redirects=False) as r:
                if r.status_code in (301,302,303,307,308):
                    url=urljoin(url,r.headers.get("Location","")); continue
                r.raise_for_status()
                chunks=[]; total=0
                for chunk in r.iter_content(65536):
                    total+=len(chunk)
                    if total>cap: raise ValueError("Download size limit")
                    chunks.append(chunk)
                return url,b"".join(chunks)
        raise ValueError("Redirect limit")

def month(v):
    if isinstance(v,(date,datetime)): return v.year,v.month
    m=re.fullmatch(r"(\d{4})[Mm-](0[1-9]|1[0-2])",str(v or "").strip())
    return tuple(map(int,m.groups())) if m else None

def main():
    today=datetime.now(timezone.utc).date()
    report={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
        "source_index":INDEX,"rows":[],"errors":[],"limitations":["Completed-month global benchmarks, not live prices or issuer realized prices.","Only the latest completed observation per series is used; no historical strategy fitting.","Missing or stale observations are not substituted."]}
    try:
        # Official stable yearly document link, refreshed via official landing page when discoverable.
        url=FALLBACK
        try:
            from html.parser import HTMLParser
            class Links(HTMLParser):
                def __init__(self): super().__init__(); self.urls=[]
                def handle_starttag(self,tag,attrs):
                    if tag=="a":
                        href=dict(attrs).get("href","")
                        if href.lower().split("?")[0].endswith("cmo-historical-data-monthly.xlsx"):
                            self.urls.append(urljoin(INDEX,href))
            _,html=fetch(INDEX,4_000_000)
            p=Links(); p.feed(html.decode("utf-8",errors="replace"))
            if p.urls: url=p.urls[0]
        except (requests.RequestException,ValueError): pass
        final,raw=fetch(url,15_000_000)
        with ZipFile(io.BytesIO(raw)) as z:
            if sum(i.file_size for i in z.infolist())>100_000_000: raise ValueError("Workbook unpacked size limit")
        report.update(source_url=final,source_sha256=hashlib.sha256(raw).hexdigest())
        book=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
        try:
            matches=[s for s in book.sheetnames if norm(s)=="monthly prices"]
            if len(matches)!=1: raise ValueError("Monthly Prices sheet missing")
            sheet=book[matches[0]]
            header=list(sheet.iter_rows(min_row=1,max_row=15,values_only=True))
            columns={}
            for key,(names,units) in SERIES.items():
                found=[]
                for i,row in enumerate(header[:-1]):
                    for j,v in enumerate(row):
                        if norm(v) in names:
                            unit=norm(header[i+1][j]).strip("()")
                            if unit in units: found.append((j,i+1,unit,str(v)))
                if len(found)==1: columns[key]=found[0]
                else: report["errors"].append({"metric":key,"type":"missing_or_ambiguous_header_unit"})
            print("COMMODITY_HEADER",json.dumps({"sheet":sheet.title,"headers":[[str(v)[:90] for v in row[:80]] for row in header[:6]],"matched":list(columns)},ensure_ascii=False))
            latest={}
            for row in sheet.iter_rows(values_only=True):
                m=month(row[0]) if row else None
                if not m or m>=(today.year,today.month): continue
                for key,(j,h,unit,label) in columns.items():
                    v=row[j] if j<len(row) else None
                    if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and v>0:
                        if key not in latest or m>latest[key][0]:
                            latest[key]=(m,v)
            for key,(m,v) in latest.items():
                j,h,unit,label=columns[key]
                end=date(m[0],m[1],calendar.monthrange(*m)[1])
                age=(today-end).days
                report["rows"].append({"metric":key,"label":label,"value":v,"unit":unit,"period_end":end.isoformat(),
                    "age_calendar_days":age,"status":"monthly_reference" if age<=62 else "stale",
                    "source_url":final,"source_sha256":report["source_sha256"],"sheet":sheet.title,"column_index":j+1,"header_row":h})
            for key in set(columns)-set(latest):
                report["errors"].append({"metric":key,"type":"no_completed_month"})
        finally: book.close()
    except (requests.RequestException,ValueError,OSError,KeyError,IndexError) as e:
        report["errors"].append({"type":type(e).__name__})
    Path("worldbank_commodity_snapshot.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    for row in report["rows"]: print("COMMODITY_ROW",json.dumps(row,ensure_ascii=False))
    print("COMMODITY_COVERAGE",len(SERIES),len(report["rows"]),sum(r["status"]=="monthly_reference" for r in report["rows"]),json.dumps(report["errors"]))
    if not any(r["status"]=="monthly_reference" for r in report["rows"]): raise SystemExit("No usable monthly references")
if __name__=="__main__":
    main()
