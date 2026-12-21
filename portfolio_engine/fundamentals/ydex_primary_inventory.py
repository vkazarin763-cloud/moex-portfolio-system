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

from portfolio_engine.fundamentals.distribution_model import number
from portfolio_engine.fundamentals.shared_cashflow_research import fmt

def reconcile(rows):
    if rows[3:5]!=[["","Девять месяцев, закончившиеся 30 сентября"],["","2026","2025"]]:
        raise ValueError("Period headers mismatch")
    ledger=json.loads(Path(__file__).with_name("ydex_cashflow_evidence_2026_12_20.json").read_bytes())
    if (ledger["ticker"],ledger["unit"],ledger["period_end"],ledger["comparison_period_end"])!=("YDEX","billion RUB","2026-09-30","2025-09-30"):
        raise ValueError("Ledger scope mismatch")
    labels={"ocf":("Чистый приток денежных средств от операционной деятельности",1),
      "ppe_intangible_purchase":("Приобретение основных средств и нематериальных активов",-1),
      "customer_loans_change":("Кредиты клиентам",1),
      "customer_deposits_and_other_financial_liabilities_change":("Клиентские депозиты и прочие финансовые обязательства Финансовых сервисов",1),
      "lease_principal_paid":("Погашение основной суммы обязательств по аренде",-1)}
    def parse(s):
        s=s.replace(" ","").replace(",",".")
        return -number(s[1:-1]) if s.startswith("(") and s.endswith(")") else number(s)
    vals={"current":{},"prior":{}}
    for key,(label,sign) in labels.items():
        matches=[row for row in rows if row[0]==label]
        if len(matches)!=1 or len(matches[0])!=3: raise ValueError("Row ambiguity")
        for side,s in zip(vals,matches[0][1:]):
            v=parse(s)*sign
            if v!=number(ledger["cashflow"][side][key]): raise ValueError("Changed financial input")
            vals[side][key]=v
    result={}
    for side,v in vals.items():
        residual=v["ocf"]-v["ppe_intangible_purchase"]
        result[side]={"residual":fmt(residual),"two_financial_lines_removed":fmt(residual-v["customer_loans_change"]-v["customer_deposits_and_other_financial_liabilities_change"]),"after_lease_principal":fmt(residual-v["lease_principal_paid"])}
    return {"period_end":ledger["period_end"],"unit":ledger["unit"],"unit_independently_reverified":False,"values":result,"fair_value":None}

def build():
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
        out["model"]=reconcile(out["cashflow_scope_rows"])
        out["status"]="same_period_rows_reconciled_unit_review_pending"
    except Exception as e: out["error_type"]=type(e).__name__
    return out

def main():
    out=build()
    Path("ydex_primary_inventory.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("YDEX_PRIMARY_INVENTORY",json.dumps(out,ensure_ascii=False),flush=True)
    if not out.get("model"): raise SystemExit("No table evidence")
if __name__=="__main__": main()
