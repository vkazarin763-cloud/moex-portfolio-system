"""Generate stable file tasks. A link alone never confirms the period or perimeter."""
import json
import re
from collections import Counter
from .queue import DATA
from .disclosure import FILE


def annual():
    for key,r in json.loads((DATA/"queue.json").read_text()).items():
        if "archive" not in r:
            continue
        yield "fy/"+key,dict(r,lane={
            "no text layer":"ocr","group name":"identity","IFRS evidence":"standard",
            "ambiguous or missing IFRS cash flow":"layout",None:"additional_fields"
        }[r.get("blocked")],months=12)


def interim(index):
    candidates={}
    for g in index:
        for period,p in sorted(g.get("quarters",{}).items(),reverse=True):
            m=re.fullmatch(r"https://(?:www\.)?e-disclosure\.ru/portal/FileLoad\.ashx\?Fileid=(\d+)",p.get("candidate",""),re.I)
            if not m or period not in ("2026Q1","2026Q2","2026Q3"):
                continue
            key="interim/"+m[1]
            task=dict(ticker=g["ticker"],issuer=g["issuer"],group_name=g["name"],lane="interim",
                      year=2026,months=int(period[-1])*3,url=FILE+m[1])
            if key in candidates and candidates[key]!=task:
                candidates[key]=None
            else:
                candidates[key]=task
    yield from ((k,v) for k,v in candidates.items() if v)
