import json,re
from model import require,stamp
from pathlib import Path

def cohort(rows):
    selected={}
    for r in rows:
        if r["cohort"] not in ("loss","short") or not r["reproduced_same_duration"]:
            continue
        y,m=max(r["reproduced_same_duration"])
        t=r["ticker"]
        require(re.fullmatch("[A-Z0-9]{2,10}",t))
        ds=[]
        for year in (y,y-1):
            d,=[d for d in r["documents"] if d["year"]==year and d["months"]==m and d["normalized"] and d["replay"]=="reproduced"]
            require(re.fullmatch("[0-9a-f]{64}",d["pdf_sha256"]))
            ds.append(d)
        selected[t]=ds
    require(len(selected)==11)
    return selected


def attach(rows,cutoff):
    pins=json.loads(Path(__file__).with_name("filings.json").read_bytes())
    sample=cohort(rows)
    require(set(sample)==set(pins))
    for row in rows:
        t=row["ticker"]
        if t not in sample:
            continue
        pin=pins[t]
        require(len(pin["documents"])==2)
        docs=[]
        for doc,ref in zip(sample[t],pin["documents"]):
            require(doc["months"]==12 and ref["end"]==str(doc["year"])+"-12-31")
            require(all(doc[k]==ref[k] for k in ("pdf_sha256","url")))
            lines=doc["normalized"]
            require(isinstance(lines,dict) and lines)
            require(stamp(doc["retrieved"])<=stamp(cutoff))
            docs.append(dict(**ref,source_sha256=doc["source_sha256"],retrieved=doc["retrieved"],
                             publication=None,verified_scope=None,archive_lines=lines))
        row["historical_filing_trace"]=dict(name=pin["name"],documents=docs,
            status="unverified_table",standard="IFRS_indicator_only",pit=False,eligible=False)

def publication_ready(doc,cut):
    # Necessary time condition only. Retrieval does not establish publication.
    return bool(doc["publication"] and stamp(doc["publication"])<=stamp(doc["retrieved"])<=stamp(cut))

def trace_summary(rows):
    for r in rows:
        trace=r.get("historical_filing_trace")
        if not trace:
            continue
        a,b=trace["documents"]
        def locator(doc):
            return ",".join(k+"@"+str(v["page"] or "?") for k,v in sorted(doc["archive_lines"].items())
                            if re.fullmatch("[a-z0-9_]{1,45}",k) and type(v.get("page")) in (int,type(None)))
        print("TRACE",r["ticker"],a["retrieved"][:10],locator(a),locator(b))
