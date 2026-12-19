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

# A number may be ungrouped or use one consistent thousands separator.
# Never infer that adjacent financial columns form a single number.
NUMBER = r"(?:-?\d+|-?\d{1,3}(?: \d{3})+|-?\d{1,3}(?:,\d{3})+|-?\d{1,3}(?:['’]\d{3})+)"
NOTE = r"\d{1,2}(?:[,;]\s*\d{1,2})*"

def parse_number(value):
    value=norm(value)
    negative=value.startswith("(") and value.endswith(")")
    if negative:
        value=value[1:-1]
        if value.startswith("-"):
            raise ValueError("Double negative")
    if not re.fullmatch(NUMBER,value):
        raise ValueError("Unrecognized integer cell")
    digits=value.replace(" ","").replace(",","").replace("'","").replace("’","")
    return str(Decimal(("-" if negative else "")+digits))

def label_prefix(raw):
    row=norm(raw)
    for metric,labels in ALIASES.items():
        for label in sorted(labels,key=len,reverse=True):
            prefix=norm(label)+" "
            if row.startswith(prefix):
                return metric,label,row[len(prefix):]
    return None

def match_row(raw):
    """Flat-text fallback: enumerate all valid splits; refuse ambiguity."""
    prefix=label_prefix(raw)
    if prefix is None:
        return None
    metric,label,tail=prefix
    tokens=tail.split()
    if not 2<=len(tokens)<=12:
        return None
    interpretations=set()
    for note_end in (0,1):
        note=tokens[0] if note_end else None
        if note is not None and not re.fullmatch(NOTE,note):
            continue
        for split in range(note_end+1,len(tokens)):
            try:
                first=parse_number(" ".join(tokens[note_end:split]))
                second=parse_number(" ".join(tokens[split:]))
            except ValueError:
                continue
            interpretations.add((note,first,second))
    if len(interpretations)!=1:
        return None
    note,first,second=next(iter(interpretations))
    return {"metric":metric,"label":label,"note":note,
            "values_in_printed_order":[first,second],"raw_row":raw[:500],
            "column_method":"unique_flat_split"}

def match_positioned_row(words):
    """Require two distinct numeric cell clusters; use coordinates, not greed."""
    if len(words)<3:
        return None
    words=sorted(words,key=lambda w:w[0])
    raw=" ".join(w[4] for w in words)
    # A gap between financial columns is normally much larger than the
    # whitespace between thousands groups. Keep bounding boxes as evidence.
    widths=sorted((w[2]-w[0])/max(1,len(w[4])) for w in words if w[2]>w[0])
    if not widths:
        return None
    gap=max(8.0,2.5*widths[len(widths)//2])
    chunks=[]
    for word in words:
        if not chunks or word[0]-chunks[-1][-1][2]>gap:
            chunks.append([word])
        else:
            chunks[-1].append(word)
    if len(chunks)<3:
        return None
    def cell(items):
        return " ".join(w[4] for w in items)
    try:
        values=[parse_number(cell(items)) for items in chunks[-2:]]
    except ValueError:
        return None
    label_words=chunks[:-2]
    note=None
    prefix=norm(" ".join(cell(items) for items in label_words))
    labels={norm(label):(metric,label) for metric,aliases in ALIASES.items() for label in aliases}
    if prefix not in labels and len(label_words)>1 and re.fullmatch(NOTE,norm(cell(label_words[-1]))):
        note=norm(cell(label_words[-1]))
        prefix=norm(" ".join(cell(items) for items in label_words[:-1]))
    if prefix not in labels:
        return None
    metric,label=labels[prefix]
    boxes=[[round(min(w[0] for w in items),2),round(min(w[1] for w in items),2),
            round(max(w[2] for w in items),2),round(max(w[3] for w in items),2)] for items in chunks[-2:]]
    return {"metric":metric,"label":label,"note":note,
            "values_in_printed_order":values,"raw_row":raw[:500],
            "column_method":"separate_pdf_cells","numeric_cell_boxes":boxes}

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

def positioned_rows(words):
    groups=[]
    for word in sorted(words,key=lambda w:((w[1]+w[3])/2,w[0])):
        y=(word[1]+word[3])/2
        if not groups or abs(y-groups[-1][0])>2.5:
            groups.append((y,[word]))
        else:
            groups[-1][1].append(word)
    return [sorted(items,key=lambda w:w[0]) for _,items in groups]

def rows_from_words(words):
    return [" ".join(w[4] for w in items) for items in positioned_rows(words)]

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
            for words in positioned_rows(page.get_text("words")):
                match=match_positioned_row(words)
                if match is None:
                    match=match_row(" ".join(w[4] for w in words))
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
