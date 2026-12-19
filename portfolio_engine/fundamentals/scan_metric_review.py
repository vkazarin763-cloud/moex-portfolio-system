"""Bounded OCR only for reviewed, image-only primary statement pages.

No guessed financial data. Every accepted row must match the independently
reviewed label, note, printed year columns and numeric values. Changed source
bytes fail closed. The original source PDF is archived by the collector.
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from hashlib import sha256
from portfolio_engine.fundamentals.pdf_metric_candidates import norm

HYDR_HASH = "f16a0a8774f6e013aac26fb2726d1d680fd900ab940836fe8d3673f22d31ab36"
HYDR_URL = "https://ar2025.rushydro.ru/downloads/book/App6.pdf"
# Zero-based PDF pages; two adjacent annual columns, RUB million.
# Exact figures from the original issuer's audited 2025 consolidated report.
HYDR_ROWS = {
    "total_assets": (9, "итого активы", "", (1756059,1365732)),
    "equity": (9, "итого капитал", "", (703593,585304)),
    "long_debt": (9, "долгосрочные заемные средства", "19", (477190,396487)),
    "short_debt": (9, "долгосрочных заемных средств", "19", (297322,171007)),
    "revenue": (10, "выручка", "24", (663772,579817)),
    "net_income": (10, "прибыль / (убыток) за год", "", (117839,-61162)),
    "operating_cash_flow": (12, "деятельности", "", (157264,117195)),
    "leases": (53, "обязательства по аренде", "", (2978,3020)),
}

def number_pattern(value):
    """Match only the reviewed integer, grouped or ungrouped."""
    digits=str(abs(value))
    # Accept missing spaces at thousands boundaries only. Every digit still
    # has to match, and the two separate values must remain separate.
    groups=f"{abs(value):,}".split(",")
    inner="(?:"+re.escape(digits)+"|"+r"\s?".join(map(re.escape,groups))+")"
    return r"(?:\("+inner+r"\)|-"+inner+r")" if value<0 else inner

def reviewed_row(text, label, note, pair):
    expected=norm(label)
    prefix=re.escape(expected)
    # OCR may insert a different number of spaces; norm collapses them.
    prefix+=r"\s+"+(re.escape(note)+r"\s+" if note else "")
    pattern=re.compile(r"^"+prefix+"("+number_pattern(pair[0])+r")\s+("+number_pattern(pair[1])+r")$")
    found=[]
    for raw in text.splitlines():
        m=pattern.fullmatch(norm(raw))
        if m:
            actual=[]
            for token in m.groups():
                neg=token.startswith("(") or token.startswith("-")
                actual.append(int(re.sub(r"\D","",token))*(-1 if neg else 1))
            found.append((tuple(actual),raw))
    if len(found)!=1:
        raise ValueError(f"{label}: expected exactly one matching reviewed row; found {len(found)}")
    return found[0]

def page_text(page):
    native=page.get_text().strip()
    if len(native)>=100:
        return native,"native_text"
    # No usable text layer. Render only this explicitly selected page.
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"page.png"
        page.get_pixmap(dpi=300,alpha=False).save(str(path))
        result=subprocess.run(
            ["tesseract",str(path),"stdout","-l","rus+eng","--psm","6"],
            capture_output=True,text=True,timeout=45,check=True,
        )
        return result.stdout,"ocr"

def verify_hydr(snapshot, root):
    import pymupdf
    if snapshot.source["url"]!=HYDR_URL or sha256(snapshot.content).hexdigest()!=HYDR_HASH:
        raise ValueError("Unreviewed HYDR scan revision")
    pages={}
    methods={}
    with pymupdf.open(stream=snapshot.content,filetype="pdf") as doc:
        if len(doc)!=71:
            raise ValueError("Unexpected HYDR scan page count")
        for i in sorted({2,*[item[0] for item in HYDR_ROWS.values()]}):
            pages[i],methods[i]=page_text(doc[i])
            (root/f"HYDR_review_page_{i+1}.txt").write_text(pages[i],encoding="utf-8")
    audit=norm(pages[2])
    if not all(token in audit for token in ("русгидро","по нашему мнению","мсфо","2025")):
        raise ValueError("Audit opinion, reporting basis or issuer not recognized in scan")
    # Verify both annual columns and units on the primary forms; their order is
    # defined by the reviewed source and checked against the exact row pairs.
    for i in (9,10,12,53):
        heading=norm(pages[i])
        if not all(token in heading for token in ("русгидро","2025","2024","рублей")):
            raise ValueError(f"Page {i+1}: identity, year or currency not verified")
    extracted={}
    evidence={}
    for metric,(page,label,note,pair) in HYDR_ROWS.items():
        try:
            values,raw=reviewed_row(pages[page],label,note,pair)
        except ValueError:
            # Expose only relevant public statement rows, without relaxing
            # any label, number or audit checks and without rerunning OCR.
            key=norm(label).split()[0]
            fragments=[line[:240] for line in pages[page].splitlines()
                       if key in norm(line) or str(abs(pair[0])) in re.sub(r"\D","",line)]
            print("HYDR_ROW_DIAGNOSTIC",metric,repr(fragments[:12]))
            raise
        extracted[metric]=values
        evidence[metric]={"page":page+1,"row":raw,"values":values,"method":methods[page]}
    metrics={}
    for i,year in enumerate((2025,2024)):
        metrics[year]={k:extracted[k][i] for k in ("revenue","net_income","total_assets","equity","operating_cash_flow")}
        metrics[year]["total_debt"]=extracted["long_debt"][i]+extracted["short_debt"][i]-extracted["leases"][i]
    return metrics,evidence
