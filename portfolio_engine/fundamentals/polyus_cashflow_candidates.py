"""Extract candidate cashflow pages from exact public Polyus PDF; no metric promotion."""
import json,subprocess,tempfile
from pathlib import Path
from hashlib import sha256
import requests

URL="https://polyus.com/upload/iblock/251/00u9arse8c1li0u0hvbq8gvc2anqqkr7.pdf"
EXPECTED="9f8437351a4091e6813a07d579d5d3d4a4f9fe876b92f4009c65738b41fda261"
def main():
    with requests.get(URL,timeout=(8,20),stream=True,allow_redirects=False) as r:
        if r.status_code!=200: raise ValueError("Source unavailable")
        chunks=[]; total=0
        for c in r.iter_content(65536):
            total+=len(c)
            if total>25_000_000: raise ValueError("Size limit")
            chunks.append(c)
    raw=b"".join(chunks)
    if sha256(raw).hexdigest()!=EXPECTED or not raw.startswith(b"%PDF-"): raise ValueError("Source changed")
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/"source.pdf"; p.write_bytes(raw)
        t=subprocess.run(["pdftotext","-layout",str(p),"-"],capture_output=True,check=True,timeout=30).stdout.decode("utf-8")
    pages=t.split("\f")
    selected=[]
    for i,page in enumerate(pages):
        lower=page.lower()
        if i<2 or 5<=i<=12 or ("денежных средств" in lower and "операционной деятельности" in lower and "инвестиционной деятельности" in lower):
            selected.append({"page":i+1,"text":page[:14000]})
    out={"research_only":True,"trading_enabled":False,"ticker":"PLZL","source_url":URL,"source_sha256":EXPECTED,"status":"income_balance_notes_candidates_cashflow_statement_not_located","pages":selected,"financial_inputs_changed":False}
    Path("polyus_cashflow_candidates.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("POLYUS_CASHFLOW_CANDIDATES",json.dumps(out,ensure_ascii=False),flush=True)
    if len(selected)<3: raise SystemExit("Financial statement pages not located")
if __name__=="__main__": main()
