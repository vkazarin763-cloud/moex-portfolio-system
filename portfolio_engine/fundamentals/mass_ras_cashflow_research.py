"""Mass RAS cashflow research, isolated from consolidated IFRS models."""
import json,re,time,tempfile,subprocess
from collections import Counter
from decimal import Decimal as D
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
import requests
from portfolio_engine.fundamentals.shared_cashflow_research import residual_sensitivity,fmt

def load(path):
    raw=Path(path).read_bytes(); obj=json.loads(raw)
    if obj.get("research_only") is not True or obj.get("trading_enabled") is not False: raise ValueError("Nonresearch input")
    return obj,sha256(raw).hexdigest()

def number(x):
    if type(x) not in (int,float): return None
    d=D(str(x))
    return d if d.is_finite() else None

def exact_url(row,p):
    oid=row.get("organization_id"); cid=p.get("correction_id")
    if type(oid) is not int or oid<=0 or type(cid) is not int or cid<=0 or p["period"]!="2025": raise ValueError("Invalid report identifiers")
    url=f"https://bo.nalog.gov.ru/download/bfo/pdf/{oid}?period=2025&detailId={cid}"
    if p.get("pdf_url")!=url: raise ValueError("Report URL mismatch")
    return url

def parse_cell(s):
    s=re.sub(r"[\s\u00a0\u202f]","",s)
    if s in ("-","—","–"): return D(0)
    if re.fullmatch(r"\(\d+\)",s): return -D(s[1:-1])
    if re.fullmatch(r"[-−]?\d+",s): return D(s.replace("−","-"))
    return None

def row_cells(page,code):
    found=[]
    for line in page.splitlines():
        # Form code must occupy its own column. Require two complete numeric cells.
        m=re.search(r"(?:^|\s{2,})"+code+r"\s{2,}(.+)$",line)
        if not m: continue
        cells=[parse_cell(x) for x in re.split(r"\s{2,}",m.group(1).strip())]
        if len(cells)==2 and all(x is not None for x in cells):
            found.append((cells,line.strip()))
    return found[0] if len(found)==1 else None

def pdf_check(session,row,p,values):
    url=exact_url(row,p)
    try:
        with session.get(url,timeout=(8,25),stream=True,allow_redirects=False,headers={"Accept":"application/pdf","User-Agent":"IssuerDisclosureResearch/1.0"}) as r:
            if r.status_code!=200: return {"status":"http_unavailable","http":r.status_code}
            raw=bytearray()
            for chunk in r.iter_content(65536):
                raw.extend(chunk)
                if len(raw)>25_000_000: return {"status":"size_limit"}
        if not raw.startswith(b"%PDF-"): return {"status":"not_pdf"}
        h=sha256(raw).hexdigest()
        with tempfile.TemporaryDirectory() as td:
            file=Path(td)/"report.pdf"; file.write_bytes(raw)
            text=subprocess.run(["pdftotext","-layout",str(file),"-"],capture_output=True,check=True,timeout=30).stdout.decode("utf-8")
        inn=row["issuer_key"].split(":",1)[1]
        identity=bool(re.search(r"(?<!\d)"+re.escape(inn)+r"(?!\d)",text))
        if not identity: return {"status":"identity_not_matched","pdf_sha256":h}
        for n,page in enumerate(text.split("\f"),1):
            a=row_cells(page,"4100"); b=row_cells(page,"4221")
            if not a or not b: continue
            # Deliberately strict: unit, report title, two years and row labels on same page.
            unit=bool(re.search(r"(?:ОКЕИ[^\n]{0,80}\b384\b|тыс\.?\s*руб)",page,re.I))
            header=bool(re.search(r"движени[ия]\s+денежных\s+средств",page,re.I) and re.search(r"2025",page) and re.search(r"2024",page))
            label=bool(re.search(r"Сальдо денежных потоков от текущих операций",a[1],re.I))
            purchase_label=bool(re.search(r"приобретени|внеоборотн",page,re.I))
            expected_a=[values["ocf_current"],values["ocf_prior"]]
            expected_b=[abs(values["purchase_current"]),abs(values["purchase_prior"])]
            if unit and header and label and purchase_label and a[0]==expected_a and all(x<=0 for x in b[0]) and [abs(x) for x in b[0]]==expected_b:
                return {"status":"pdf_text_rows_match_visual_review_pending","pdf_sha256":h,"page":n,"unit":"thousand RUB","source_url":url}
        return {"status":"pdf_text_match_not_established","pdf_sha256":h}
    except (requests.RequestException,ValueError,OSError,subprocess.SubprocessError,UnicodeError) as e:
        return {"status":"unavailable","error_type":type(e).__name__}

def main():
    f,fh=load("fns_disclosure_probe.json"); p,ph=load("mass_fundamental_profiles.json")
    if p["fns_sha256"]!=fh: raise ValueError("Source mismatch")
    source={r["issuer_key"]:r for r in f["rows"]}
    if len(source)!=len(f["rows"]) or set(source)!={x["issuer_key"] for x in p["profiles"]}: raise ValueError("Coverage mismatch")
    rows=[]; candidates=[]
    for x in p["profiles"]:
        s=source[x["issuer_key"]]
        if s["tickers"]!=x["tickers"]: raise ValueError("Ticker mismatch")
        out={"issuer_key":x["issuer_key"],"tickers":x["tickers"],"status":"withheld","reporting_basis":"RAS_legal_entity","fair_value":None,"group_conclusion_allowed":False}
        if x["model_status"]=="preliminary_legal_entity_ratios_unit_consistency_unverified":
            reports=[r for r in s["reports"] if r["period"]=="2025" and r["basis"]=="RAS_legal_entity"]
            if len(reports)!=1 or reports[0]["correction_id"]!=x["correction_id"]: raise ValueError("Report mismatch")
            r=reports[0]
            if str(r["forms"].get("fundsMovement"))=="0710005":
                v=r["financial_fields"]["raw_values"]
                vals={k:number(v.get("fundsMovement."+field)) for k,field in {
                    "ocf_current":"current4100","ocf_prior":"previous4100","purchase_current":"current4221","purchase_prior":"previous4221"}.items()}
                if all(v is not None for v in vals.values()):
                    a,b=vals["ocf_current"],abs(vals["purchase_current"])
                    c,d=vals["ocf_prior"],abs(vals["purchase_prior"])
                    # No absolute RUB values or stress output before PDF text corroboration.
                    out.update(status="raw_cashflow_candidate_unit_and_sign_unverified",period_end="2025-12-31",
                        source_reports_sha256=s["reports_sha256"],correction_id=r["correction_id"],
                        raw_form_coverage="4100_and_4221_both_periods",
                        candidate_signs={"current_purchase":"negative" if vals["purchase_current"]<0 else "nonnegative","prior_purchase":"negative" if vals["purchase_prior"]<0 else "nonnegative"})
                    candidates.append((out,s,r,vals))
                else: out["status"]="missing_cashflow_fields"
            else: out["status"]="missing_cashflow_form"
        rows.append(out)
    # Check up to eight documents on the same public FNS host. No repeated requests after access denial.
    with requests.Session() as session:
        for out,s,r,v in candidates[:8]:
            audit=pdf_check(session,s,r,v)
            out["pdf_audit"]=audit
            if audit["status"]=="pdf_text_rows_match_visual_review_pending":
                out["status"]=audit["status"]
                a,b=v["ocf_current"],abs(v["purchase_current"])
                c,d=v["ocf_prior"],abs(v["purchase_prior"])
                out.update(unit=audit["unit"],residual=fmt(a-b),prior_residual=fmt(c-d),
                    sensitivity=residual_sensitivity(a,b),calculation_status="conditional_pdf_text_only_not_group_fcfe")
            print("RAS_CASH_PDF",",".join(out["tickers"]),audit["status"],audit.get("http",""),flush=True)
            if audit.get("http") in (401,403,429): break
            time.sleep(1)
    result={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),
      "source_sha256":{"fns":fh,"profiles":ph},"rows":rows,
      "limitations":["FY2025 legal-entity RAS only. Form 0710005 rows 4100 and 4221 are a selected cash residual, not complete capex or group FCFE.",
       "Missing form lines never treated as zero. PDF text match requires visual review; unverified raw units/signs never promoted to RUB.",
       "Bounded public PDF retrieval on FNS only, no redirect, no attempt to bypass access controls. No valuations or ranking."]}
    Path("mass_ras_cashflow_research.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print("MASS_RAS_CASH_COVERAGE",len(rows),len(candidates),json.dumps(dict(Counter(r["status"] for r in rows))),flush=True)
    print("MASS_RAS_CASH_PDF",json.dumps(dict(Counter(r["pdf_audit"]["status"] for r in rows if "pdf_audit" in r))),flush=True)
if __name__=="__main__": main()
