"""Yandex official HTML source inventory; no automatic financial promotion."""
import json
from pathlib import Path
from hashlib import sha256
from datetime import datetime,timezone
from html.parser import HTMLParser
import requests

URL="https://ir.yandex.ru/financial-releases?report=q3&year=2026"
class Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows=[]; self.row=None; self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=="tr": self.row=[]
        elif tag in ("td","th") and self.row is not None: self.cell=[]
    def handle_data(self,data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self,tag):
        if tag in ("td","th") and self.cell is not None:
            self.row.append(" ".join(" ".join(self.cell).split())); self.cell=None
        elif tag=="tr" and self.row is not None:
            if self.row: self.rows.append(self.row)
            self.row=None; self.cell=None

def main():
    out={"research_only":True,"trading_enabled":False,"ticker":"YDEX","source_url":URL,
         "checked_at":datetime.now(timezone.utc).isoformat(),"status":"unavailable","financial_inputs_changed":False,"new_reporting_period":False}
    try:
        with requests.get(URL,timeout=(8,20),stream=True,allow_redirects=False) as r:
            if r.status_code!=200 or "text/html" not in r.headers.get("Content-Type","").lower(): raise ValueError("Unexpected response")
            chunks=[]; total=0
            for chunk in r.iter_content(65536):
                total+=len(chunk)
                if total>8_000_000: raise ValueError("HTML size limit")
                chunks.append(chunk)
        raw=b"".join(chunks); p=Tables(); p.feed(raw.decode("utf-8"))
        out["source_sha256"]=sha256(raw).hexdigest()
        out["table_row_count"]=len(p.rows)
        start=[i for i,row in enumerate(p.rows) if row and row[0]=="ДВИЖЕНИЕ ДЕНЕЖНЫХ СРЕДСТВ ОТ ОПЕРАЦИОННОЙ ДЕЯТЕЛЬНОСТИ"]
        if len(start)==1:
            out["cashflow_scope_rows"]=p.rows[max(0,start[0]-5):start[0]+65]
        terms=("денежн","cash flow","cash flows","финансовых услуг","financial services","основных средств","property and equipment","аренд","lease")
        out["candidate_rows"]=[row[:20] for row in p.rows if any(t in " ".join(row).lower() for t in terms)][:100]
        out["status"]="html_table_candidates_require_scope_review" if out["candidate_rows"] else "html_retrieved_no_matching_tables"
    except Exception as e: out["error_type"]=type(e).__name__
    Path("ydex_primary_inventory.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("YDEX_PRIMARY_INVENTORY",json.dumps(out,ensure_ascii=False),flush=True)
    if not out.get("candidate_rows"): raise SystemExit("No table evidence")
if __name__=="__main__": main()
