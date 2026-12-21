"""Resumable annual document review. No execution or database access."""
import argparse
import json
import re
from pathlib import Path
from .annual import ERRORS, reason, compare
from .disclosure import Cache, clean
from .statements import pdf_pages, ifrs, normalized

DATA=Path(__file__).resolve().parents[2]/"docs/portfolio/data"


def inspect(cache,g,r):
    raw,archive=cache.read(r["document"])
    result=dict(archive=archive,available_by=archive["retrieved_at"])
    try:
        table,source=cache.read(g["source"]["url"])
        if source["sha256"]!=g["source"]["sha256"]:
            raise ValueError("table revision changed")
        titles=re.findall(r"<h1\b[^>]*>.*?</h1>",table.decode(),re.S)
        if len(titles)!=1 or not re.search(r" \("+re.escape(g["ticker"])+r"[,)]",clean(titles[0])):
            raise ValueError("title mismatch")
        name=clean(titles[0]).split(" (")[0]
        result["group_name"]=name
        result["pdf_sha256"],pages=pdf_pages(raw)
        result["sparse_pages"]=[i for i,p in enumerate(pages[:20],1) if len(p.strip())<100]
        result["scope_pages"]=[i for i,p in enumerate(pages,1)
                               if re.search(r"дочерн.{1,55}(?:групп|компани|обществ|организаци)",normalized(p))]
        if not any(p.strip() for p in pages):
            raise ValueError("no text layer")
        p=ifrs(pages,name,r["year"])
        result.update(primary=p,cfo_check=compare(dict(value=str(p["cfo"]),currency=p["currency"],
                                                       scale=p["scale"]),r["metrics"].get("cfo")))
    except ERRORS as exc:
        result["blocked"]=reason(exc)
    return result


def process(cache,path,limit):
    state=json.loads(path.read_text()) if path.exists() else {}
    saved={r["document"]:r for r in json.loads((DATA/"annual.json").read_text())["records"]
           if r.get("archive") and r["standard"]=="msfo"}
    attempts=0
    for g in map(json.loads,(DATA/"inventory-2025.jsonl").read_text().splitlines()):
        for r in g.get("years",[]):
            url=r["document"]
            if not url:
                continue
            key=f'{g["issuer"]}/{r["year"]}/{url.split("=")[-1]}'
            old=state.get(key,{})
            if old and (not old.get("retry") or old["attempts"]>=3):
                continue
            if attempts>=limit or cache.disabled:
                return
            row=dict(ticker=g["ticker"],issuer=g["issuer"],year=r["year"],url=url,
                     published_at=None,eligible=False,attempts=old.get("attempts",0)+1)
            prev=saved.get(url)
            if prev and (prev["year"],prev["issuer"])==(r["year"],g["issuer"]):
                row.update({k:prev[k] for k in ("archive","pdf_sha256","blocked","primary") if k in prev})
                row.update(reused="annual.json",available_by=prev["archive"]["retrieved_at"])
            else:
                try:
                    row.update(inspect(cache,g,r))
                except ERRORS as exc:
                    if cache.offline and str(exc)=="cache miss":
                        continue
                    row.update(blocked=reason(exc),retry=reason(exc)!="HTTP 404")
            attempts+=1
            state[key]=row
            tmp=path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state,ensure_ascii=False,sort_keys=True,indent=1)+"\n")
            tmp.replace(path)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--cache",required=True,type=Path)
    p.add_argument("--state",required=True,type=Path)
    p.add_argument("--offline",action="store_true")
    p.add_argument("--limit",type=int,default=10)
    args=p.parse_args()
    process(Cache(args.cache,args.offline),args.state,args.limit)
