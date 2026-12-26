"""Generate stable file tasks. A link alone never confirms the period or perimeter."""
import json
import re
from pathlib import Path
DATA=Path(__file__).resolve().parents[2]/"docs/portfolio/data"
FILE="https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid="
VERSION=1


def annual():
    base=json.loads((DATA/"queue.json").read_text())
    extra=json.loads((DATA/"recovered-annual-links-2026-12-26.json").read_text())
    for key,r in extra.items():
        if key in base:
            # The existing archived revision remains authoritative; never
            # replace an already processed or conflicting original.
            continue
        if key!=f"{r['issuer']}/{r['year']}/{r['url'].split('=')[-1]}" or r.get('eligible') is not False or r.get('reviewed') is not False or not re.fullmatch(re.escape(FILE)+r"\d+",r['url']):
            raise ValueError("invalid recovered filing candidate")
        base[key]=r
    for key,r in base.items():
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

def pending_keys(index,state):
    for k,t in [*annual(),*interim(index)]:
        old=state.get(k,{})
        if old.get("version")==VERSION and not (old.get("retry") and old["attempts"]<3):
            continue
        yield k,t
