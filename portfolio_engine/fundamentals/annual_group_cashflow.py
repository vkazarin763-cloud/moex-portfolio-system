"""Catalog-bound annual group cashflow extraction, preserving source and table coordinates."""
import argparse,json,re,tempfile
from collections import Counter
from decimal import Decimal as D
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
from portfolio_engine.fundamentals.issuer_document_collector import load_catalog,collect_one
from portfolio_engine.fundamentals.pdf_metric_candidates import positioned_rows,norm,parse_number
from portfolio_engine.fundamentals.shared_cashflow_research import residual_sensitivity,fmt

TARGETS={"HYDR":("русгидро","rushydro"),"ALRS":("алроса","alrosa"),"NLMK":("новолипецк","нлмк","nlmk"),"RAGR":("русагро","rusagro"),"OZON":("озон","ozon")}
LABELS={
 "ocf":("чистый приток денежных средств от операционной деятельности","чистые денежные средства от операционной деятельности","денежные средства от операционной деятельности","денежные средства, полученные от операционной деятельности","чистые денежные средства, полученные от операционной деятельности","чистые денежные средства, поступившие от операционной деятельности","net cash from operating activities","net cash generated from operating activities","net cash provided by operating activities","net cash flows from operating activities"),
 "ppe_and_intangibles":("приобретение основных средств и нематериальных активов","приобретение основных средств и нематериальных активов,","purchase of property, plant and equipment and intangible assets","purchases of property, plant and equipment and intangible assets","acquisition of property, plant and equipment and intangible assets"),
 "ppe":("приобретение основных средств","purchase of property, plant and equipment","acquisition of property, plant and equipment"),
 "intangibles":("приобретение нематериальных активов","purchase of intangible assets","acquisition of intangible assets"),
}
ALIASES={norm(label):key for key,labels in LABELS.items() for label in labels}

def cells(words):
    words=sorted(words,key=lambda w:w[0])
    widths=sorted((w[2]-w[0])/max(1,len(w[4])) for w in words if w[2]>w[0])
    if not widths: return []
    gap=max(8,2.5*widths[len(widths)//2])
    chunks=[]
    for w in words:
        if not chunks or w[0]-chunks[-1][-1][2]>gap: chunks.append([w])
        else: chunks[-1].append(w)
    return [{"text":" ".join(w[4] for w in c),"box":[round(min(w[0] for w in c),2),round(min(w[1] for w in c),2),round(max(w[2] for w in c),2),round(max(w[3] for w in c),2)]} for c in chunks]

def amount(text):
    if norm(text) in ("–","—","-"): return D(0)
    return D(parse_number(text.replace("−","-")))

def match(words):
    c=cells(words)
    if len(c)<3: return None
    label=norm(" ".join(x["text"] for x in c[:-2]))
    if label not in ALIASES and len(c)>3 and re.fullmatch(r"\d{1,2}(?:[,;]\s*\d{1,2})*",c[-3]["text"]):
        label=norm(" ".join(x["text"] for x in c[:-3]))
    if label not in ALIASES: return None
    try: values=[str(amount(x["text"])) for x in c[-2:]]
    except (ValueError,ArithmeticError): return None
    return {"metric":ALIASES[label],"label":label,"values_printed":values,"cells":c[-2:]}

def unit(text):
    t=norm(text)
    found=[]
    for u,aliases in {"million RUB":("миллионах российских рублей","миллионах рублей","млн российских рублей","млн руб","millions of russian rubles","rub million"),"thousand RUB":("тысячах рублей","тыс. руб","thousands of russian rubles"),"million USD":("миллионах долларов сша","млн долларов сша","millions of us dollars","usd million")}.items():
        if any(a in t for a in aliases): found.append(u)
    return found[0] if len(found)==1 else None

def year_pair(page,boxes):
    # Require explicit two-year heading aligned to the same right-edge columns.
    first,second=boxes
    for row in positioned_rows(page.get_text("words")):
        if not row or min(w[1] for w in row)>=min(first[1],second[1]): continue
        if min(w[1] for w in row)>page.rect.height*.45: continue
        left=[w for w in row if re.fullmatch(r"2025(?:г\.)?",w[4])]
        right=[w for w in row if re.fullmatch(r"2024(?:г\.)?",w[4])]
        if len(left)==len(right)==1 and left[0][0]<right[0][0] and abs(left[0][2]-first[2])<45 and abs(right[0][2]-second[2])<45:
            return [2025,2024]
    return None

def inspect(snapshot,root):
    import pymupdf
    t=snapshot.ticker
    out={"ticker":t,"source_url":snapshot.source["url"],"source_sha256":snapshot.digest,"status":"no_unambiguous_cashflow_table","fair_value":None,"group_conclusion_allowed":False,"rows":[]}
    with pymupdf.open(stream=snapshot.content,filetype="pdf") as doc:
        intro=norm(" ".join(doc[i].get_text() for i in range(min(5,len(doc)))))
        if not any(n in intro for n in TARGETS[t]): out["status"]="issuer_name_not_observed_in_cover"; return out
        out["cover_group_hint"]=bool(re.search(r"консолидирован|consolidated",intro))
        out["cover_ifrs_hint"]=bool(re.search(r"мсфо|ifrs",intro))
        out["cover_year_hint"]="2025" in intro
        if not all(out[k] for k in ("cover_group_hint","cover_ifrs_hint","cover_year_hint")):
            out["status"]="group_basis_or_year_not_observed"; return out
        # Search primary statement pages only, not annual-report commentary or arbitrary notes.
        for i in range(min(len(doc),35)):
            page=doc[i]; text=page.get_text(); head=norm(text[:1200])
            if not any(h in head for h in ("отчет о движении денежных средств","отчёт о движении денежных средств","statement of cash flows","cash flow statement")): continue
            u=unit(text)
            for w in positioned_rows(page.get_text("words")):
                r=match(w)
                if r:
                    y=year_pair(page,[c["box"] for c in r["cells"]])
                    out["rows"].append({**r,"page":i+1,"unit":u,"year_order":y})
        # Save selected page images for subsequent visual review, never claim it occurred.
        for i in sorted({r["page"] for r in out["rows"]}):
            doc[i-1].get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False).save(str(root/f"{t}_page_{i}.png"))
    rows=out["rows"]
    valid=[r for r in rows if r["unit"] and r["year_order"]==[2025,2024]]
    by={k:[r for r in valid if r["metric"]==k] for k in LABELS}
    o=by["ocf"]
    combined=by["ppe_and_intangibles"]; ppe=by["ppe"]; ints=by["intangibles"]
    purchases=combined if len(combined)==1 and not ppe and not ints else ppe+ints if not combined and len(ppe)==len(ints)==1 else []
    if len(o)==1 and purchases and len({r["unit"] for r in o+purchases})==1:
        current,prior=map(D,o[0]["values_printed"])
        vals=[list(map(D,r["values_printed"])) for r in purchases]
        if all(x<=0 for pair in vals for x in pair):
            spend=[-sum(pair[j] for pair in vals) for j in (0,1)]
            out.update(status="conditional_text_rows_visual_review_pending",unit=o[0]["unit"],period_end="2025-12-31",prior_period_end="2024-12-31",residual=fmt(current-spend[0]),prior_residual=fmt(prior-spend[1]),sensitivity=residual_sensitivity(current,spend[0]),cash_definition="reported operating cash flow less selected cash purchases of PPE and intangible assets",audit_opinion_verified=False)
    return out

def main():
    import pymupdf  # Fail explicitly before any network requests if missing.
    parser=argparse.ArgumentParser()
    parser.add_argument("--tickers",nargs="+",choices=sorted(TARGETS),default=list(TARGETS))
    args=parser.parse_args()
    root=Path("annual_group_cashflow_evidence"); root.mkdir(exist_ok=True)
    records=[]
    catalog={x["ticker"]:x for x in load_catalog()}
    with tempfile.TemporaryDirectory() as td:
        for t in dict.fromkeys(args.tickers):
            try:
                issuer=catalog[t]
                if t=="HYDR":
                    # The old CDN path returned 404; use the previously downloaded alternative.
                    issuer={**issuer,"sources":[s for s in issuer["sources"] if s["url"]=="https://ar2025.rushydro.ru/downloads/book/App6.pdf"]}
                snapshot,attempts=collect_one(issuer,Path(td))
                if not snapshot: r={"ticker":t,"status":"source_unavailable","attempts":attempts,"fair_value":None}
                else: r=inspect(snapshot,root)
            except Exception as e: r={"ticker":t,"status":"extraction_unavailable","error_type":type(e).__name__,"fair_value":None}
            records.append(r)
            print("GROUP_CASH_ROW",json.dumps(r,ensure_ascii=False),flush=True)
    out={"research_only":True,"trading_enabled":False,"observed_at":datetime.now(timezone.utc).isoformat(),"rows":records,
         "limitations":["Catalog sources only, FY2025 comparison. Group/IFRS cover hints are not audited accounting basis verification. Candidate rows and calculations remain preliminary pending visual and scope review.","No inference from missing rows; no OCR or cross-source arithmetic; no fair value or orders."]}
    (root/"annual_group_cashflow.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("GROUP_CASH_COVERAGE",len(records),json.dumps(dict(Counter(r["status"] for r in records))),flush=True)
if __name__=="__main__": main()
