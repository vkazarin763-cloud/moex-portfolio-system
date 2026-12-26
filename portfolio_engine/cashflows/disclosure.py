"""Public annual tables and linked issuer archives. No credentials, no trading state."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import time
import subprocess
from tempfile import TemporaryDirectory

import requests

from ..paper.market import checkpoint

IF = "https://investfuture.ru/financials/"
FILE = "https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid="
EM = "https://investemika.ru/"
LABELS = {"Опер.денежный поток":"cfo","CAPEX":"capex","FCF":"reported_fcf","Выручка":"revenue"}
UNITS = {"млрд руб":("RUB",9),"млн руб":("RUB",6),"млн $":("USD",6),"млрд $":("USD",9)}


def roster():
    return {t:g for g in checkpoint()["identity"]["issuer_groups"] for t in g["tickers"]}


def clean(fragment):
    return " ".join(unescape(re.sub(r"<[^>]*>","",fragment)).split())


def table_rows(html):
    return [re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>",row,re.S)
            for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>",html,re.S)]


def numeric(raw):
    s = raw.replace(" ","").replace(",",".").replace("−","-")
    if not re.fullmatch(r"-?\d+(?:\.\d+)?",s):
        return None
    return Decimal(s)


class _FilingLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids=set()

    def handle_starttag(self,tag,attrs):
        if tag!='a':
            return
        hrefs=[v for k,v in attrs if k=='href' and isinstance(v,str)]
        if len(hrefs)!=1:
            return
        m=re.fullmatch(r"https://(?:www\.)?e-disclosure\.ru/portal/FileLoad\.ashx\?Fileid=([0-9]+)",hrefs[0])
        if m:
            self.ids.add(m[1])


def canonical_filing_link(fragment):
    """Allow only exact HTTPS archive links; both provider host aliases."""
    p=_FilingLinks()
    p.feed(fragment)
    return FILE+next(iter(p.ids)) if len(p.ids)==1 else None


def parse_if(html, ticker, standard, year):
    label = {"msfo":"МСФО","rsbu":"РСБУ"}[standard]
    tables = [t for t in re.findall(r"<table\b[^>]*>(.*?)</table>",html,re.S)
              if clean(t).startswith(f"{label}: {ticker}, {year} год")]
    if len(tables)!=1:
        raise ValueError("annual table identity")
    header,*body = table_rows(tables[0])
    if list(map(clean,header))[:4] != ["Показатель","Единицы",f"{year} год",f"{year-1} год"]:
        raise ValueError("period headers")
    fields = {}
    for cells in body:
        if len(cells)!=len(header):
            continue
        name = clean(cells[0]).split(",")[0].strip()
        if name in (*LABELS,"Финансовый отчет","Дата отчета","Валюта отчета"):
            if name in fields:
                raise ValueError("ambiguous row")
            fields[name]=cells
    records=[]
    for col,yr in ((2,year),(3,year-1)):
        rec=dict(ticker=ticker,year=yr,standard=standard,metrics={},published_at=None,
                 report_date=None,document=None,eligible=False)
        if "Дата отчета" in fields:
            dt=clean(fields["Дата отчета"][col])
            if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}",dt):
                rec["report_date"]=datetime.strptime(dt,"%d.%m.%Y").date().isoformat()
        currency=clean(fields["Валюта отчета"][col]) if "Валюта отчета" in fields else None
        if "Финансовый отчет" in fields:
            rec["document"]=canonical_filing_link(fields["Финансовый отчет"][col])
        for field,key in LABELS.items():
            if field not in fields:
                continue
            cells=fields[field]
            unit=clean(cells[1])
            v=numeric(clean(cells[col]))
            if unit not in UNITS or v is None or currency!=UNITS[unit][0]:
                continue
            rec["metrics"][key]=dict(value=str(v),unit=unit,currency=currency,
                                      scale=UNITS[unit][1],method="InvestFuture / "+field)
        records.append(rec)
    return records


class Cache:
    def __init__(self, path, offline=False):
        self.offline=offline
        self.path=path
        self.path.mkdir(exist_ok=True,parents=True)
        self.disabled=set()
        self.session=requests.Session()
        self.last=0
        self.transport_failures={}

    def pace(self):
        time.sleep(max(0,1.1-time.monotonic()+self.last))
        self.last=time.monotonic()

    def status(self,host,status):
        if status in (401,403,429):
            self.disabled.add(host)
        if status!=200:
            raise RuntimeError("HTTP "+str(status))

    def request_bytes(self,url,host,limit):
        with self.session.get(url,timeout=(8,25),stream=True,allow_redirects=False) as r:
            self.status(host,r.status_code)
            raw=bytearray()
            for chunk in r.iter_content(65536):
                raw.extend(chunk)
                if len(raw)>limit:raise ValueError("oversized")
        return bytes(raw)

    def curl_archive(self,url,host,limit):
        """One same-URL alternate HTTP client for transport interruption only.

        Never follow redirects, change identity, bypass TLS, retry HTTP denial,
        or access hosts outside the existing public archive allowlist.
        """
        if not re.fullmatch(re.escape(FILE)+r"\d+",url) or not 0<limit<=35_000_000:
            raise ValueError("unsupported archive fallback")
        with TemporaryDirectory() as d:
            dst=Path(d)/"archive"
            try:
                p=subprocess.run(["curl","--disable","--silent","--show-error","--fail","--proto","=https",
                    "--max-redirs","0","--connect-timeout","8","--max-time","25",
                    "--max-filesize",str(limit),"--output",str(dst),"--write-out","%{http_code}",url],
                    capture_output=True,timeout=30,check=False)
            except (OSError,subprocess.TimeoutExpired) as exc:
                raise requests.ConnectionError("archive alternate client unavailable") from exc
            code=p.stdout.decode("ascii",errors="replace").strip()
            if re.fullmatch(r"[1-5]\d{2}",code):self.status(host,int(code))
            if p.returncode==63:raise ValueError("oversized")
            if p.returncode!=0 or code!="200":
                raise requests.ConnectionError("archive alternate transport failed")
            if not dst.is_file() or not 0<dst.stat().st_size<=limit:raise ValueError("archive response size")
            with dst.open("rb") as f:raw=f.read(limit+1)
            if len(raw)>limit:raise ValueError("oversized")
            return raw

    def transport_failure(self,host):
        self.transport_failures[host]=self.transport_failures.get(host,0)+1
        if self.transport_failures[host]>=2:
            self.disabled.add(host)
            print("PUBLIC ARCHIVE transport deferred after two failed requests",flush=True)

    def read(self,url):
        if not (re.fullmatch(re.escape(IF)+r"[a-z0-9-]+/reports/(msfo|rsbu)/20\d\d",url)
                or re.fullmatch(re.escape(FILE)+r"\d+",url)
                or re.fullmatch(re.escape(EM)+r"[a-z0-9_]*",url)):
            raise ValueError("unsupported source")
        key=sha256(url.encode()).hexdigest()
        meta=self.path/(key+".json")
        if meta.exists():
            info=json.loads(meta.read_text())
            raw=(self.path/key).read_bytes()
            if info["url"] != url or sha256(raw).hexdigest()!=info["sha256"]:
                raise ValueError("invalid cache")
            return raw,info
        if self.offline:
            raise RuntimeError("cache miss")
        host=url.split("/")[2]
        if host in self.disabled:raise RuntimeError("deferred")
        self.pace()
        limit=35_000_000 if url.startswith(FILE) else 3_000_000
        try:
            raw=self.request_bytes(url,host,limit)
        except (requests.exceptions.SSLError,requests.exceptions.ProxyError):
            # Do not try another client after certificate or proxy failures.
            self.disabled.add(host)
            raise
        except (requests.ConnectionError,requests.Timeout,requests.exceptions.ChunkedEncodingError):
            if not url.startswith(FILE):raise
            self.pace()
            try:
                raw=self.curl_archive(url,host,limit)
                print("PUBLIC ARCHIVE alternate transport succeeded",flush=True)
            except (requests.ConnectionError,requests.Timeout):
                self.transport_failure(host)
                raise
        self.transport_failures[host]=0
        if not raw or (url.startswith(FILE) and not raw.startswith((b"PK",b"%PDF-",bytes.fromhex("377abcaf271c"),b"Rar!\x1a\x07\x01"))):
            raise ValueError("unexpected file type")
        info=dict(url=url,sha256=sha256(raw).hexdigest(),retrieved_at=datetime.now(timezone.utc).isoformat())
        (self.path/key).write_bytes(raw)
        meta.write_text(json.dumps(info))
        return raw,info


def fetch(cache, tickers, year, documents):
    known=roster()
    if not 1<=len(tickers)<=30 or len(set(tickers))!=len(tickers) or not set(tickers)<=known.keys():
        raise ValueError("outside bounded inventory")
    for standard in ("msfo","rsbu"):
        for ticker in tickers:
            try:
                raw,_=cache.read(IF+f"{ticker.lower()}/reports/{standard}/{year}")
                record=parse_if(raw.decode(),ticker,standard,year)[0]
                if documents and record["document"]:
                    cache.read(record["document"])
                print(standard,ticker,len(record["metrics"]),bool(record["document"]),flush=True)
            except (ValueError,RuntimeError,requests.RequestException) as exc:
                print(standard,ticker,str(exc) if type(exc) is RuntimeError else type(exc).__name__,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path,required=True)
    parser.add_argument("--year",type=int,required=True)
    parser.add_argument("--documents",action="store_true")
    parser.add_argument("tickers",nargs="+")
    args=parser.parse_args()
    fetch(Cache(args.cache),args.tickers,args.year,args.documents)
