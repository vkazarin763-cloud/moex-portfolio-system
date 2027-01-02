import json,sys,re
from pathlib import Path

def cohort(rows):
    selected={}
    for r in rows:
        if r["cohort"] not in ("loss","short") or not r["reproduced_same_duration"]:
            continue
        y,m=max(r["reproduced_same_duration"])
        t=r["ticker"]
        assert re.fullmatch("[A-Z0-9]{2,10}",t)
        ds=[]
        for year in (y,y-1):
            d,=[d for d in r["documents"] if d["year"]==year and d["months"]==m and d["normalized"] and d["replay"]=="reproduced"]
            assert re.fullmatch("[0-9a-f]{64}",d["pdf_sha256"])
            ds.append(d)
        selected[t]=ds
    assert len(selected)==11
    return selected

if __name__=="__main__":
    for t,ds in cohort(json.loads(Path(sys.argv[1]).read_bytes())["rows"]).items():
        for d in ds:
            url=d["url"]
            print("PUBLIC",t,d["year"],d["months"],d["pdf_sha256"],url if re.fullmatch(r"https://(www\.)?e-disclosure\.ru/portal/FileLoad\.ashx\?Fileid=\d+",url,re.I) else "unmapped",d["source_sha256"]==d["pdf_sha256"])
