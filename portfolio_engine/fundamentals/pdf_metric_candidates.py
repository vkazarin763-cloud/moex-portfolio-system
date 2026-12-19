"""Conservative document-wide discovery of financial row evidence.

Candidates are not financial statements. Neither headings nor text extraction
prove issuer identity, audit opinion, reporting basis, year order or units.
Keep page and raw row for review. Never fill gaps or resolve conflicts by value.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
import re
import unicodedata

MAX_PAGES = 300
MAX_PER_METRIC = 30
ALIASES = {
    "revenue": ("выручка","итого выручка","итого выручка от реализации",
                "revenue","total revenue","revenues"),
    "net_income": ("прибыль за год","прибыль за отчетный год","прибыль",
                   "чистая прибыль","прибыль (убыток) за год","прибыль / (убыток) за год",
                   "profit for the year","net profit","net income","profit (loss) for the year"),
    "total_assets": ("итого активы","итого активов","всего активов","total assets"),
    "equity": ("итого капитал","итого капитала","всего капитал","total equity"),
    "total_debt": ("заемные средства","кредиты и займы","кредиты и облигации",
                   "долговые обязательства","borrowings","loans and borrowings","debt"),
    "long_debt": ("долгосрочные заемные средства","долгосрочные кредиты и займы",
                  "long-term borrowings","non-current borrowings","long-term debt"),
    "short_debt": ("краткосрочные заемные средства","краткосрочные кредиты и займы",
                   "текущая часть долгосрочных заемных средств","current borrowings",
                   "short-term borrowings","short-term debt"),
    "operating_cash_flow": ("чистый приток денежных средств от операционной деятельности",
                            "чистые денежные средства от операционной деятельности",
                            "денежные средства от операционной деятельности",
                            "денежные средства, полученные от операционной деятельности",
                            "net cash from operating activities",
                            "net cash generated from operating activities",
                            "net cash provided by operating activities",
                            "net cash flows from operating activities"),
}
REQUIRED = ("revenue","net_income","total_assets","equity","total_debt","operating_cash_flow")

def norm(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().replace("ё","е").split())

# Require exactly two numeric columns, optionally preceded by a short note.
# Thousands separators must be consistent. A dash is not silently made zero.
NUMBER = r"(?:\(-?\d{1,3}(?:[ ,'\u2019]\d{3})+\)|\(-?\d+\)|-?\d{1,3}(?:[ ,'\u2019]\d{3})+|-?\d+)"

def parse_number(value):
    return str(Decimal(value.replace(" ","").replace(",","").replace("'","").replace("’","").replace("(","-").replace(")","")))

def match_row(raw):
    row=norm(raw)
    for metric, labels in ALIASES.items():
        for label in sorted(labels,key=len,reverse=True):
            # Keep note-number ambiguity explicit instead of selecting a parse.
            m=re.fullmatch(re.escape(norm(label))+r"\s+(?:(\d{1,2}(?:[,;]\s*\d{1,2})*)\s+)?("+NUMBER+r")\s+("+NUMBER+r")",row)
            if m:
                return {"metric":metric,"label":label,"note":m[1],
                        "values_in_printed_order":[parse_number(m[2]),parse_number(m[3])],
                        "raw_row":raw[:500]}
    return None

def page_context(text):
    text=norm(text)
    hints=[]
    for key,words in {
        "balance":("финансовом положении","бухгалтерский баланс","financial position","balance sheet"),
        "income":("прибыли или убытке","прибылях и убытках","совокупном доходе","profit or loss","income statement","comprehensive income"),
        "cashflow":("движении денежных средств","cash flows","cash flow statement"),
        "equity":("изменениях капитала","changes in equity"),
    }.items():
        if any(w in text for w in words): hints.append(key)
    units=[]
    for key,words in {"RUB_million":("миллионах российских рублей","миллионах рублей","млн российских рублей","млн руб","millions of russian rubles","rub million"),
                      "RUB_thousand":("тысячах рублей","тыс. руб","thousands of russian rubles","rub thousand")}.items():
        if any(w in text for w in words): units.append(key)
    return {"table_hints":hints,"unit_hints":units,
            "years_present":[y for y in (2025,2024) if re.search(r"\b"+str(y)+r"\b",text)]}

def rows_from_words(words):
    groups=[]
    for word in sorted(words,key=lambda w:((w[1]+w[3])/2,w[0])):
        y=(word[1]+word[3])/2
        if not groups or abs(y-groups[-1][0])>2.5:
            groups.append((y,[word]))
        else:
            groups[-1][1].append(word)
    return [" ".join(w[4] for w in sorted(items,key=lambda w:w[0])) for _,items in groups]

def discover_candidates(content, *, source_sha256):
    import pymupdf
    candidates=defaultdict(list)
    counts=defaultdict(int)
    textless=[]
    pages_read=0
    with pymupdf.open(stream=content,filetype="pdf") as doc:
        total=len(doc)
        for i in range(min(total,MAX_PAGES)):
            page=doc[i]
            text=page.get_text().strip()
            if len(text)<100:
                textless.append(i+1)
                continue
            pages_read+=1
            context=page_context(text)
            for raw in rows_from_words(page.get_text("words")):
                match=match_row(raw)
                if not match: continue
                metric=match["metric"]
                counts[metric]+=1
                if len(candidates[metric])<MAX_PER_METRIC:
                    candidates[metric].append({**match,"page":i+1,**context})
    # This is coverage of candidate rows, not coverage of verified metrics.
    debt_present=bool(counts["total_debt"] or (counts["long_debt"] and counts["short_debt"]))
    missing=[m for m in REQUIRED if not (debt_present if m=="total_debt" else counts[m])]
    return {"source_sha256":source_sha256,"page_count":total,"pages_examined":min(total,MAX_PAGES),
            "text_pages":pages_read,"textless_pages":textless,
            "truncated":total>MAX_PAGES,"candidate_counts":dict(counts),
            "missing_candidate_metrics":missing,"candidates":dict(candidates),
            "status":"candidate_review_required","eligible_for_scoring":False}
