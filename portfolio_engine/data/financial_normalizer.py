"""Conservative source-bound normalization. Candidate facts, never verified inputs."""
import calendar,json,re
from collections import Counter,defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from portfolio_engine.fundamentals.integrated_issuer_research import load

ALIASES={
    "revenue":("revenue","total revenue","выручка","итого выручка"),
    "operating_profit":("operating profit","profit from operations","операционная прибыль","прибыль от операционной деятельности"),
    "adjusted_ebitda":("adjusted ebitda","скорректированная ebitda"),
    "ebitda":("ebitda",),
    "oibda":("oibda",),
    "adjusted_oibda":("adjusted oibda","скорректированная oibda"),
    "net_profit":("net profit","profit for the period","profit for the year","чистая прибыль","прибыль за период","прибыль за год"),
    "operating_cash_flow":("net cash from operating activities","net cash provided by operating activities","чистые денежные средства от операционной деятельности","чистый денежный поток от операционной деятельности"),
    "cash_ppe_intangible_purchases_signed":("purchase of ppe and intangible assets","purchase of property, plant and equipment and intangible assets","приобретение основных средств и нематериальных активов"),
    "reported_capex":("capital expenditures","capital expenditure","capex","капитальные затраты"),
    "cash_interest_paid_signed":("interest paid","уплаченные проценты","проценты уплаченные"),
    "cash_tax_paid_net_signed":("income tax paid, net","налог на прибыль уплаченный, нетто"),
    "lease_principal_signed":("repayment of lease liabilities","погашение обязательств по аренде"),
    "cash_generated_from_operations":("cash generated from operations","денежные средства, полученные от операционной деятельности"),
}
def clean(s):return " ".join(str(s).casefold().replace("ё","е").split())
LABEL={clean(a):m for m,aa in ALIASES.items() for a in aa}
# Exact cell or isolated textual unit: no bare currency symbols or implicit scale.
UNITS={
    "млн руб.":("RUB",6),"млн руб":("RUB",6),"млрд руб.":("RUB",9),"млрд руб":("RUB",9),
    "тыс. руб.":("RUB",3),"тыс. руб":("RUB",3),
    "rub mln":("RUB",6),"rub mn":("RUB",6),"rub bln":("RUB",9),"rub bn":("RUB",9),
    "million rub":("RUB",6),"billion rub":("RUB",9),"millions of russian rubles":("RUB",6),
    "usd mln":("USD",6),"usd mn":("USD",6),"usd bln":("USD",9),"usd bn":("USD",9),
    "million usd":("USD",6),"billion usd":("USD",9),"млн долл. сша":("USD",6),
    "в миллионах рублей":("RUB",6),"в миллионах российских рублей":("RUB",6),
    "в миллионах долларов сша":("USD",6),"in millions of us dollars":("USD",6),
}
def unit(texts):
    hits=set()
    for x in texts:
        s=clean(x).strip("()")
        if s in UNITS:hits.add(UNITS[s])
        # Do not infer units from a mention buried in narrative.
    return next(iter(hits)) if len(hits)==1 else None
def period(s,annual=False):
    s=clean(s).replace(" ","").replace(".","")
    if annual and re.fullmatch(r"20\d{2}",s):s="fy"+s
    m=re.fullmatch(r"(3m|6m|9m|12m|3м|6м|9м|12м|h1|1h|fy|г)(20\d{2}|\d{2})",s)
    if not m:return None
    kind,y=m.groups();year=int(y)+(2000 if len(y)==2 else 0)
    if not 2000<=year<=date.today().year:return None
    month={"3m":3,"3м":3,"6m":6,"6м":6,"9m":9,"9м":9,"12m":12,"12м":12,"fy":12,"г":12,"h1":6,"1h":6}[kind]
    return (date(year,1,1).isoformat(),date(year,month,calendar.monthrange(year,month)[1]).isoformat(),month)
def numeric(s):
    if s is None:return None
    s=str(s).strip().replace("\u2212","-").replace("\u00a0"," ").replace("\u202f"," ")
    neg=s.startswith("(") and s.endswith(")")
    if neg:s=s[1:-1].strip()
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?: \d{3})+)(?:[.,]\d+)?",s):return None
    if neg and s.startswith(("-","+")):return None
    # Comma with three decimals can mean a thousands separator; withhold.
    if re.search(r",\d{3}$",s):return None
    v=Decimal(s.replace(" ","").replace(",","."))
    return -v if neg else v
def scope(texts):
    s=" ".join(clean(x) for x in texts if x is not None)
    if re.search(r"\b(?:рсбу|ras)\b|неконсолидирован|standalone|separate financial statements",s):
        return "legal_entity_or_conflicting_scope"
    if re.search(r"консолидирован|consolidated",s) and re.search(r"\b(?:мсфо|ifrs)\b|international financial reporting standards",s):
        return "explicit_consolidated_ifrs_text"
    return "scope_not_established"
def fields(s):return [(m.group().strip(),m.start(),m.end()) for m in re.finditer(r"\S(?:.*?\S)?(?= {2,}|$)",s)]
def xlsx(hit):
    cells=hit["cells"];headers=hit["headers"]
    names={LABEL[clean(x)] for x in cells if x is not None and clean(x) in LABEL}
    if len(names)!=1:return None,"metric_label_missing_or_ambiguous"
    metric=next(iter(names))
    units=unit([x for row in headers for x in row if x is not None]+[x for x in cells if x is not None])
    if not units:return None,"explicit_unit_missing_or_ambiguous"
    candidates=[]
    for i,header in enumerate(headers,1):
        if i>=hit["row"]:continue
        # Annual columns only when explicitly paired with an accounting basis and a flow statement.
        basisrow=headers[i-2] if i>=2 else []
        flow=any(re.search(r"отчет о прибыли|income statement|profit or loss|отчет о движении денежных средств",clean(x)) for row in headers[:i-1] for x in row if x)
        mapping={j:period(x,annual=True) for j,x in enumerate(header) if x is not None and flow and j<len(basisrow) and clean(basisrow[j])=="ifrs 16" and period(x,annual=True)}
        if not mapping: mapping={j:period(x) for j,x in enumerate(header) if x is not None and period(x)}
        if len(mapping)>=2 and len(set(mapping.values()))==len(mapping):candidates.append((i,mapping))
    if not candidates or any(m!=candidates[0][1] for _,m in candidates):return None,"period_columns_missing_or_conflicting"
    rowno,mapping=candidates[0]
    values=[]
    for j,p in mapping.items():
        v=numeric(cells[j]) if j<len(cells) else None
        if v is not None:values.append((j+1,p,v))
    if len(values)<2:return None,"insufficient_numeric_period_values"
    basis=scope([hit["sheet"]]+[x for row in headers for x in row])
    return (metric,units,basis,values,{"sheet":hit["sheet"],"row":hit["row"],"period_header_row":rowno}),None
def pdf(hit):
    parts=fields(hit["text"])
    if not parts or clean(parts[0][0]) not in LABEL:return None,"metric_label_missing_or_ambiguous"
    metric=LABEL[clean(parts[0][0])]
    nums=parts[1:]
    if len(nums)==3 and re.fullmatch(r"\d{1,2}(?:,\s*\d{1,2})?(?:\s*\([а-яa-z]\))?",nums[0][0],re.I) and re.search(r"примечан|notes?", " ".join(hit.get("page_header",[])),re.I):nums=nums[1:]
    if len(nums)<2 or any(numeric(x[0]) is None for x in nums):return None,"numeric_columns_not_exact"
    # Local preceding header required; page-level units alone cannot establish columns.
    preced=hit.get("preceding",[])
    units=unit(hit.get("page_header",[])+preced+[x[0] for line in preced for x in fields(line)])
    if not units:return None,"explicit_unit_missing_or_ambiguous"
    matches=[]
    for line in preced:
        p=fields(line)
        ps=[x for x in p if period(x[0])]
        if not ps:
            context=clean(" ".join(preced))
            month=6 if re.search(r"шесть месяцев.*30 июня|six months.*30 june",context) else 9 if re.search(r"девять месяцев.*30 сентября|nine months.*30 september",context) else None
            if month:
                ps=[(str(month)+"m"+re.match(r"20\d{2}",x[0])[0],x[1],x[2]) for x in p if re.fullmatch(r"20\d{2}(?:\s*г\.?)?",x[0])]
        if len(ps)!=len(nums):continue
        if any(abs(a[2]-b[2])>6 for a,b in zip(ps,nums)):continue
        periods=[period(x[0]) for x in ps]
        if len(set(periods))!=len(periods):continue
        matches.append(periods)
    if not matches or any(x!=matches[0] for x in matches):return None,"period_columns_missing_or_conflicting"
    basis=scope(hit.get("document_header",[])+hit.get("page_header",[]))
    values=[(i+1,p,numeric(x[0])) for i,(p,x) in enumerate(zip(matches[0],nums))]
    return (metric,units,basis,values,{"page":hit["page"],"line":hit["line"]}),None
def main():
    d,h=load("unified_report_extraction.json")
    discovery,dh=load("unified_report_discovery.json")
    if d["source_sha256"]!=dh:raise ValueError("Discovery lineage")
    allowed={(r["source"]["ticker"],x["url"]):r["issuer_key"] for r in discovery["rows"] if r["source"] for x in r["document_candidates"]}
    rows=[];gaps=Counter();seen=set();samples=Counter()
    for doc in d["rows"]:
        key=(doc["ticker"],doc["url"])
        if key not in allowed or key in seen or doc["promotion_allowed"] is not False:raise ValueError("Document lineage")
        seen.add(key)
        for hit in doc.get("candidates",[]):
            parsed,why=(xlsx(hit) if doc["kind"]=="xlsx" else pdf(hit))
            if why:
                gaps[why]+=1
                key_sample=(doc["ticker"],why)
                if samples[key_sample]<2:
                    samples[key_sample]+=1
                    sample={k:hit[k] for k in ("sheet","row","cells","headers","page","line","text","preceding","page_header") if k in hit}
                    print("NORMALIZER_SAMPLE",json.dumps({"ticker":doc["ticker"],"reason":why,"sample":sample},ensure_ascii=False),flush=True)
                continue
            metric,(currency,scale),basis,vals,loc=parsed
            for col,(start,end,months),value in vals:
                rows.append({"issuer_key":allowed[key],"ticker":doc["ticker"],"metric":metric,
                    "period_start":start,"period_end":end,"period_months":months,
                    "currency":currency,"source_scale_power":scale,"source_value":str(value),
                    "value_in_currency_units":str(value*(Decimal(10)**scale)),
                    "scope_status":basis,"source_url":doc["url"],"source_sha256":doc["sha256"],
                    "accounting_basis":("IFRS 16" if doc["kind"]=="xlsx" and clean(hit["headers"][loc["period_header_row"]-2][col-1])=="ifrs 16" else None) if doc["kind"]=="xlsx" and loc["period_header_row"]>=2 and len(hit["headers"][loc["period_header_row"]-2])>=col else None,
                    "location":{**loc,"column":col},"status":"normalized_candidate_unverified",
                    "promotion_allowed":False})
    # Conflicting same-document candidates remain visible but not eligible for aggregation.
    groups=defaultdict(list)
    for r in rows:
        k=tuple(r[x] for x in ("issuer_key","source_sha256","metric","period_start","period_end","currency"))
        groups[k].append(r)
    for rr in groups.values():
        if len({Decimal(x["value_in_currency_units"]) for x in rr})>1:
            for x in rr:x["status"]="conflicting_normalized_candidates"
    counts={"normalized_observations":len(rows),"issuers":len({r["issuer_key"] for r in rows}),
        "explicit_consolidated_scope_observations":sum(r["scope_status"]=="explicit_consolidated_ifrs_text" for r in rows),
        "conflicting_observations":sum(r["status"]=="conflicting_normalized_candidates" for r in rows),
        "promoted_financial_inputs":0}
    out={"research_only":True,"trading_enabled":False,"source_sha256":h,"counts":counts,
        "withheld_candidate_counts":dict(gaps),"rows":rows,
        "limitations":["Exact aliases and explicit period/unit headers only. Bare year labels, quarter-only flows, balances and ambiguous punctuation are withheld.",
            "Document title/scope text is a candidate indication, not proof of table consolidation or accounting basis.",
            "No conversion between currencies; scale only. Signed cash rows preserve source signs; no net debt or FCFE inference.",
            "All observations require table scope, accounting definition, comparative-period and arithmetic checks before financial model use."]}
    Path("normalized_financial_candidates.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
    for row in rows[:80]:
        print("NORMALIZED_FACT",json.dumps(row,ensure_ascii=False),flush=True)
    print("FINANCIAL_NORMALIZER",json.dumps(counts),flush=True)
    print("NORMALIZER_GAPS",json.dumps(dict(gaps)),flush=True)
def selftest():
    assert period("9M26")==("2026-01-01","2026-09-30",9)
    assert period("Q3 2026") is None and period("2025") is None
    assert numeric("(1 234,50)")==Decimal("-1234.50")
    assert numeric("1,234") is None and numeric("—") is None
    assert unit(["млрд руб.","RUB bln"])==("RUB",9)
    assert unit(["млрд руб.","USD mln"]) is None
    x={"sheet":"Consolidated IFRS","row":4,"headers":[["RUB bln","9M25","9M26"]],"cells":["Revenue","602.324","668.733"]}
    v,why=xlsx(x);assert why is None and v[0]=="revenue" and v[3][1][2]==Decimal("668.733")
    print("NORMALIZER_SELFTEST passed",flush=True)
if __name__=="__main__":
    selftest()
    main()
