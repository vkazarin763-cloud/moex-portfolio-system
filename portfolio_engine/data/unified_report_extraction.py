"""Bounded candidate extraction from official PDFs and XLSX, never promotes metrics."""
import json,re,io,zipfile,subprocess,tempfile
from pathlib import Path
from hashlib import sha256
from collections import Counter
from urllib.parse import urlsplit
import requests
import openpyxl
from portfolio_engine.data.issuer_disclosure_inventory import SOURCES as CORE,safe_url
from portfolio_engine.data.priority_issuer_sources import SOURCES as PRIORITY
from portfolio_engine.fundamentals.integrated_issuer_research import load
from portfolio_engine.data.financial_normalizer import LABEL,clean
PATTERN=re.compile(r"выручка|revenue|ebitda|oibda|операционн.{0,30}прибыл|operating profit|денежн.{0,50}операцион|cash.{0,40}operating|капитальн.{0,20}затрат|capital expenditure|borrowings|заемн|заёмн|чист.{0,15}долг|net debt",re.I)
def fetch(url,hosts):
    if not safe_url(url,hosts): raise ValueError("Host scope")
    with requests.get(url,stream=True,allow_redirects=False,timeout=(8,20)) as r:
        r.raise_for_status()
        if r.status_code!=200: raise ValueError("Redirect or partial response")
        b=bytearray()
        for c in r.iter_content(65536):
            b.extend(c)
            if len(b)>25_000_000: raise ValueError("Size limit")
    return bytes(b)
def extract(raw):
    if raw.startswith(b"%PDF-"):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"report.pdf";p.write_bytes(raw)
            s=subprocess.run(["pdftotext","-layout","-f","1","-l","40",str(p),"-"],capture_output=True,timeout=25,check=True).stdout.decode("utf-8")
        hits=[]
        pages=s.split("\f")
        document_header=pages[0].splitlines()[:35]
        for i,page in enumerate(pages,1):
            lines=page.splitlines()
            for j,line in enumerate(lines):
                if PATTERN.search(line):
                    hits.append({"page":i,"line":j+1,"text":line[:500],"context":lines[max(0,j-2):j+2],"page_header":lines[:min(j,25)],"preceding":lines[max(0,j-12):j],"document_header":document_header})
                    if len(hits)>=100:return "pdf",hits
        return "pdf",hits
    if raw.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if sum(x.file_size for x in z.infolist())>100_000_000:raise ValueError("Expanded size limit")
            if "xl/workbook.xml" not in z.namelist():raise ValueError("Not XLSX")
        wb=openpyxl.load_workbook(io.BytesIO(raw),read_only=True,data_only=True,keep_links=False)
        hits=[]
        try:
            for ws in wb.worksheets[:25]:
                headers=[]
                for i,row in enumerate(ws.iter_rows(max_row=min(ws.max_row or 300,300),max_col=min(ws.max_column or 80,80),values_only=True),1):
                    vals=[str(x)[:300] if x is not None else None for x in row]
                    if i<=8:headers.append(vals)
                    if any(clean(x) in LABEL for x in vals if x):
                        hits.append({"sheet":ws.title,"row":i,"cells":vals,"headers":headers.copy()})
                        if len(hits)>=400:return "xlsx",hits
            return "xlsx",hits
        finally:wb.close()
    raise ValueError("Unsupported document")
def main():
    d,h=load("unified_report_discovery.json")
    registry={**CORE,**PRIORITY};out=[]
    for r in d["rows"]:
        if not r["source"]:continue
        t=r["source"]["ticker"]
        candidates=[x for x in r["document_candidates"] if urlsplit(x["url"]).path.lower().endswith((".pdf",".xlsx"))]
        candidates.sort(key=lambda x:(not bool(re.search(r"мсфо|ifrs|financial statements|финансов.{0,20}отч",x["label"],re.I)),not bool(re.search(r"2026",x["label"]+" "+x["url"]))))
        for x in candidates[:2]:
            item={"ticker":t,"url":x["url"],"label":x["label"],"status":"unavailable","period_end":None,"promotion_allowed":False}
            try:
                raw=fetch(x["url"],registry[t][1]);kind,hits=extract(raw)
                item.update(sha256=sha256(raw).hexdigest(),kind=kind,candidates=hits,status="unverified_metric_candidates" if hits else "no_metric_candidates")
            except Exception as e:item["error_type"]=type(e).__name__
            out.append(item)
            print("REPORT_EXTRACTION",t,item["status"],len(item.get("candidates",[])),item.get("error_type",""),flush=True)
    counts=dict(Counter(x["status"] for x in out))
    Path("unified_report_extraction.json").write_text(json.dumps({"research_only":True,"trading_enabled":False,"source_sha256":h,"rows":out,"counts":counts},ensure_ascii=False,indent=2))
    print("REPORT_EXTRACTION_COUNTS",json.dumps(counts),flush=True)
if __name__=="__main__":main()
