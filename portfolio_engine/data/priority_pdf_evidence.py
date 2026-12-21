"""Shared bounded PDF extraction for priority issuer statements."""
import json,tempfile,subprocess
from pathlib import Path
from hashlib import sha256
import requests
SOURCES={
"RUAL_FY2025":"https://rusal.ru/upload/iblock/c54/klmopdivznm4jibbv02i6a7yy9ywgp7b/RUSAL_Consolidated_Financial_Statements_for_12m2025_RUS.pdf",
"MOEX":"https://www.moex.com/media/msfo/summary-micex-rts-fs-3q2026-rus-final.pdf",
"RUAL":"https://rusal.ru/upload/iblock/c58/1gwd96z0mqgs97uvn21ape5kdb8s9p90/RUSAL-Consolidated-Interim-Condensed-Financial-Statements-for-the-six_month-period-ended-30-June-2026-RUS.pdf",
"RTKM":"https://www.company.rt.ru/upload/protected/iblock/0d5/c07uajoht0z1dolmq87qzlynu4k0t1p0/RTC_IFRS_Press-release_3q2026_RUS.pdf"}
def extract(t,url):
    with requests.get(url,stream=True,timeout=(8,25),allow_redirects=False) as r:
        if r.status_code!=200: raise ValueError("HTTP status")
        raw=bytearray()
        for c in r.iter_content(65536):
            raw.extend(c)
            if len(raw)>25000000: raise ValueError("Size limit")
    if not raw.startswith(b"%PDF-"): raise ValueError("Not PDF")
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/"source.pdf";p.write_bytes(raw)
        s=subprocess.run(["pdftotext","-layout",str(p),"-"],capture_output=True,check=True,timeout=45).stdout.decode("utf8")
    pages=[]
    for i,p in enumerate(s.split("\f")):
        l=p.lower()
        if i<2 or (("выручка" in l or "денежных средств" in l or "комиссионные" in l or "процентные доходы" in l) and ("2025" in l and ("2026" in l or "2024" in l))):
            pages.append({"page":i+1,"text":p[:12000]})
    return {"ticker":t,"url":url,"sha256":sha256(raw).hexdigest(),"status":"candidate_text_review_required","pages":pages[:12]}
def main():
    rows=[]
    for t,u in SOURCES.items():
        try: r=extract(t,u)
        except Exception as e: r={"ticker":t,"url":u,"status":"unavailable","error_type":type(e).__name__}
        rows.append(r)
        print("PRIORITY_PDF",json.dumps(r,ensure_ascii=False),flush=True)
    Path("priority_pdf_evidence.json").write_text(json.dumps({"research_only":True,"trading_enabled":False,"financial_inputs_changed":False,"rows":rows},ensure_ascii=False,indent=2))
    if not any(r["status"]=="candidate_text_review_required" for r in rows): raise SystemExit("No documents extracted")
if __name__=="__main__":main()
