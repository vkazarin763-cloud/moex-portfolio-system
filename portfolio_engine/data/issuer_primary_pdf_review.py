"""Download selected official PDF documents; extract bounded evidence, not verified metrics."""
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin, urlsplit
import requests

# Exact document links returned by disclosure inventory run 50512822812.
DOCUMENTS=[
 ("MTSS","mts_q3_release","https://storage.ir.mts.ru/mts-ir/images/documents/results/МТС 3 кв. 2026 Пресс-релиз.pdf",{"storage.ir.mts.ru","ir.mts.ru"}),
 ("X5","x5_q3_release","https://www.x5.ru/wp-content/uploads/2026/10/x5_q3_2026_financial_results_rus.pdf",{"www.x5.ru","x5.ru"}),
 ("PLZL","polyus_financial_usd","https://polyus.com/upload/iblock/c46/vcptl3qbrdgg94wot2rwx8rr2hd8q821.pdf",{"polyus.com","www.polyus.com"}),
 ("PLZL","polyus_financial_rub","https://polyus.com/upload/iblock/251/00u9arse8c1li0u0hvbq8gvc2anqqkr7.pdf",{"polyus.com","www.polyus.com"}),
]
MAX_BYTES=25_000_000
MAX_PAGES=12
LABELS=re.compile(r"выручк|чист(?:ая|ой|ую)\s+прибыл|прибыл[ьи]\s+за\s+период|операционн\w+\s+прибыл|финансов\w+\s+расход|чист\w+\s+долг|oibda|ebitda|операционн\w+\s+деятельност|revenue|net income|profit for the period|operating profit",re.I)
HEADERS=re.compile(r"млн|млрд|тыс\.|million|thousand|мсфо|ifrs|за\s+девять|за\s+шесть|30\s+(?:июня|сентября)|2026|2025",re.I)
NUMBERS=re.compile(r"\d")

def safe(url,hosts):
    p=urlsplit(url)
    return p.scheme=="https" and p.hostname in hosts and p.username is None and p.password is None and p.port in (None,443)

def fetch(url,hosts):
    with requests.Session() as s:
        for _ in range(4):
            if not safe(url,hosts): raise ValueError("Non-allowlisted PDF URL")
            with s.get(url,timeout=(10,25),stream=True,allow_redirects=False,headers={"Accept":"application/pdf,application/octet-stream","User-Agent":"IssuerDisclosureResearch/1.0"}) as r:
                if r.status_code in (301,302,303,307,308):
                    url=urljoin(url,r.headers.get("Location",""))
                    continue
                if r.status_code!=200: raise RuntimeError("HTTP "+str(r.status_code))
                chunks=[]; total=0
                for chunk in r.iter_content(65536):
                    total+=len(chunk)
                    if total>MAX_BYTES: raise ValueError("PDF too large")
                    chunks.append(chunk)
                raw=b"".join(chunks)
                if not raw.startswith(b"%PDF-"): raise ValueError("Missing PDF signature")
                return url,raw
        raise ValueError("Redirect limit")

def run(cmd,timeout=60):
    return subprocess.run(cmd,check=True,capture_output=True,timeout=timeout).stdout.decode("utf-8",errors="replace")

def process(item):
    t,name,url,hosts=item
    root=Path("primary_documents")/name
    root.mkdir(parents=True,exist_ok=True)
    row={"ticker":t,"id":name,"source_url":url,"inventory_run":50512822812,
         "observed_at":datetime.now(timezone.utc).isoformat(),"status":"unavailable","financial_values_verified":False}
    try:
        final,raw=fetch(url,hosts)
        pdf=root/"source.pdf"
        pdf.write_bytes(raw)
        row.update(final_url=final,sha256=sha256(raw).hexdigest(),bytes=len(raw))
        info=run(["pdfinfo",str(pdf)])
        m=re.search(r"^Pages:\s*(\d+)",info,re.M)
        if not m or int(m.group(1))<=0: raise ValueError("Invalid page count")
        pages=int(m.group(1)); selected=min(pages,MAX_PAGES)
        row.update(pages=pages,extracted_pages=selected)
        full=run(["pdftotext","-f","1","-l",str(selected),"-layout",str(pdf),"-"])
        (root/"extracted_layout.txt").write_text(full,encoding="utf-8")
        evidence=[]; render_pages={1}
        for p,page in enumerate(full.split("\f")[:selected],1):
            lines=page.splitlines()
            headers=[{"line":i+1,"text":s.strip()[:280]} for i,s in enumerate(lines) if HEADERS.search(s) and len(s.strip())>5][:8]
            matches=[{"line":i+1,"text":s.strip()[:360]} for i,s in enumerate(lines) if LABELS.search(s) and NUMBERS.search(s)][:12]
            if matches:
                evidence.append({"page":p,"header_candidates":headers,"row_candidates":matches})
                if len(render_pages)<5: render_pages.add(p)
        for p in sorted(render_pages):
            run(["pdftoppm","-f",str(p),"-l",str(p),"-r","125","-png","-singlefile",str(pdf),str(root/f"page_{p}")])
        row.update(status="extracted_for_review" if evidence else "no_matching_text_rows",
                   layout_text_sha256=sha256(full.encode()).hexdigest(),evidence=evidence,rendered_pages=sorted(render_pages))
    except (requests.RequestException,ValueError,RuntimeError,subprocess.SubprocessError,OSError) as exc:
        row["error_type"]=type(exc).__name__
        if isinstance(exc,RuntimeError) and re.fullmatch(r"HTTP \d{3}",str(exc)): row["http_error"]=str(exc)
    return row

def main():
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows=list(pool.map(process,DOCUMENTS))
    report={"research_only":True,"trading_enabled":False,"financial_baseline_updated":False,
            "source_inventory_run":50512822812,"rows":rows,
            "limitations":["Selected primary PDFs, not a full disclosure universe.",
              "Text rows and header candidates require visual review of rendered pages, issuer identity, periods, currency and units.",
              "No inference of new reporting periods from publication date or filename. No auto-replacement of baseline."]}
    Path("issuer_primary_pdf_review.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# Первичные документы для сверки","| Эмитент | Документ | Статус | Страниц |","|---|---|---|---:|"]
    for row in rows:
        print("PRIMARY_PDF",row["id"],row["status"],row.get("pages",0),row.get("sha256",""),row.get("error_type",""))
        lines.append("| "+row["ticker"]+" | "+row["id"]+" | "+row["status"]+" | "+str(row.get("pages",0))+" |")
        for p in row.get("evidence",[])[:4]:
            print("PRIMARY_PAGE",row["id"],p["page"],json.dumps(p,ensure_ascii=False))
    lines+=["","Данные не перенесены в финансовую базу. Визуальная проверка требуется."]
    Path("issuer_primary_pdf_review.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("PRIMARY_COVERAGE",len(rows),sum(r["status"]=="extracted_for_review" for r in rows))
    if not any(r["status"]=="extracted_for_review" for r in rows): raise SystemExit("No usable primary PDF")
if __name__=="__main__":
    main()
