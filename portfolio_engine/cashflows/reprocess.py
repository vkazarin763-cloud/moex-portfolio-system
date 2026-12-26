"""One-way evidence review. No trading permissions and no implicit approvals."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
from time import monotonic
from .bulk import extract, MODEL
from .queue import DATA, Cache, ERRORS, reason
from .statements import pdf_pages, unpack_pdf, normalized
from .statement_rows import extract_rows, variants, identity
from .tasks import annual, interim

from .tasks import pending_keys as jobs, VERSION


def aliases(index):
    names=defaultdict(set)
    for _,r in annual():
        names[r["issuer"]].add(r.get("group_name"))
    for r in json.loads((DATA/"annual.json").read_text())["records"]:
        names[r["issuer"]].add(r.get("group_name"))
    for r in index:
        names[r["issuer"]].add(r.get("name"))
    registry=DATA.parents[2]/"portfolio_engine/fundamentals/issuer_registry.json"
    for r in json.loads(registry.read_text())["mappings"]:
        names["INN:"+r["issuer"]["inn"]].add(r["issuer"]["legal_name"])
    owners=defaultdict(set)
    for issuer,group in names.items():
        for name in variants(group):
            owners[name].add(issuer)
    result=defaultdict(set)
    for name,ids in owners.items():
        if len(ids)==1:
            result[next(iter(ids))].add(name)
    return result


def ocr_report(raw,model,digest,path):
    dest=path/(digest+".json") if path else None
    if dest and dest.exists():
        return json.loads(dest.read_text())
    return extract(unpack_pdf(raw),model)


def examine(task,cache,names,model,ocr_path=None,text_path=None):
    raw,meta=cache.read(task["url"])
    if "archive" in task and task["archive"]["sha256"]!=meta["sha256"]:
        raise ValueError("archive revision")
    target=text_path/task["pdf_sha256"] if text_path and task.get("pdf_sha256") else None
    if target and target.exists():
        digest=task["pdf_sha256"]
        pages=target.read_text().split("\f")
    else:
        digest,pages=pdf_pages(raw)
    if task.get("pdf_sha256",digest)!=digest:
        raise ValueError("PDF revision")
    result=dict(pdf_sha256=digest,source=meta,eligible=False,approved=False,version=VERSION,
                issuer=task["issuer"],ticker=task["ticker"],year=task["year"],months=task["months"],
                lane=task["lane"],perimeter_verified=False)
    # A mixed PDF can carry native auditor notes but only scan statement
    # tables. For a known OCR-lane candidate with missing cash rows, inspect
    # scanned pages too; preserve the original substantive native text.
    native_values,native_issues=extract_rows(pages,task["year"],task["months"])
    from .reviewed_annual_cash_rows import review as exact_cash_review
    exact=exact_cash_review(task,raw,pages,model)
    if exact:
        result["reviewed_cash_rows"]={k:v for k,v in exact.items() if k not in ("values","issues","identity")}
        if "ocr" in exact:result["ocr"]=exact["ocr"]
    if exact is None and (not any(p.strip() for p in pages) or (task.get("lane")=="ocr" and not {"cfo","cash_capex"}<=native_values.keys())):
        o=ocr_report(raw,model,digest,ocr_path)
        pages=list(pages)
        max_page=max([len(pages),20]+[int(i) for i in list(o["headers"])+list(o["pages"])])
        pages+=[""]*(max_page-len(pages))
        filled=[]
        for i,p in list(o["headers"].items())+list(o["pages"].items()):
            n=int(i)-1
            if len(re.findall(r"[А-Яа-яA-Za-z]",pages[n]))<100 or n+1 in filled:
                pages[n]=p
                if n+1 not in filled:filled.append(n+1)
        result.update(ocr=dict(model=MODEL,headers=len(o["headers"]),full_pages=list(map(int,o["pages"])),filled_sparse_pages=filled))
    who=identity(pages,task["issuer"].split(":")[1],names[task["issuer"]])
    if exact and not who:who=dict(alias=exact["identity"],inn=None)
    result["identity_candidate"]=who
    result["ifrs_indicator"]=bool(re.search(r"\bмсфо\b|\bifrs\b|международн\w+ стандарт\w+ финансовой отчетности|international financial reporting standards",
                                               normalized(" ".join(pages[:15]))))
    values,issues=(extract_rows(pages,task["year"],task["months"]) if "ocr" in result and exact is None else (native_values,native_issues))
    if exact:
        values={**values,**exact["values"]}
        issues=list(dict.fromkeys(issues+exact["issues"]))
    if not who:
        issues.append("identity")
    if not result["ifrs_indicator"]:
        issues.append("standard")
    if "ocr" in result:
        issues.append("OCR requires independent review")
    scope=normalized(" ".join(pages[:15]))
    if "финансовой отчетности специального назначения" in scope:
        issues.append("special-purpose reporting scope")
    if re.search(r"мнения с оговоркой|мнение с оговоркой|вывода с оговоркой|вывод с оговоркой",scope):
        issues.append("audit qualification observed")
    if not values:
        issues.append("no unambiguous rows")
    primary=task.get("primary",{})
    if "cfo" in primary and "cfo" in values:
        obs=values["cfo"]
        if (obs["currency"],obs["scale"],obs["value"])!=(primary["currency"],primary["scale"],primary["cfo"]):
            issues.append("CFO conflict")
    if "CFO conflict" in issues:
        for field in ("cfo","cash_capex","fcf_proxy"):
            values.pop(field,None)
    if primary:
        src=dict(currency=primary["currency"],scale=primary["scale"],page=primary["page"])
        if "cfo" not in values and "duplicate:cfo" not in issues:
            values["cfo"]=dict(src,value=primary["cfo"],method=primary["method"])
        if "fcf_proxy" in primary and "CFO conflict" not in issues and "cfo" in values:
            if "fcf_proxy" in values and values["fcf_proxy"]["value"]!=primary["fcf_proxy"]:
                issues.append("FCF conflict")
            elif "fcf_proxy" not in values:
                values["fcf_proxy"]=dict(src,value=primary["fcf_proxy"],method=primary["formula"])
                values["cash_capex"]=dict(src,value=-sum(primary["signed_purchases"].values()),method="negative sum of signed purchases")
    if values and "no unambiguous rows" in issues:
        issues.remove("no unambiguous rows")
    result.update(observations=values,issues=list(dict.fromkeys(issues)))
    return result


def write(path,state):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(state,ensure_ascii=False,sort_keys=True,indent=1)+"\n")
    temp.replace(path)


def run(args):
    cache=Cache(args.cache,args.offline)
    state=json.loads(args.state.read_text()) if args.state.exists() else {}
    index=list(map(json.loads,args.index.read_text().splitlines()))
    names=aliases(index)
    start=monotonic()
    count=0
    for k,t in jobs(index,state):
        if count>=args.limit or cache.disabled or monotonic()-start>args.seconds:
            break
        if args.offline and not (cache.path/(sha256(t["url"].encode()).hexdigest()+".json")).exists():
            continue
        attempts=state.get(k,{}).get("attempts",0)+1
        try:
            r=examine(t,cache,names,args.model,args.ocr_path,args.text_path)
        except ERRORS as exc:
            r=dict(version=VERSION,ticker=t["ticker"],issuer=t["issuer"],lane=t["lane"],url=t["url"],
                   eligible=False,approved=False,error=reason(exc),retry=reason(exc) not in ("HTTP 404","archive revision","PDF revision"))
        state[k]=dict(r,attempts=attempts)
        write(args.state,state)
        count+=1
    print(count,round(monotonic()-start,3))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("state","cache","model","index","ocr-path","text-path"):
        p.add_argument("--"+name,type=Path,required=name not in ("ocr-path","text-path"))
    p.add_argument("--limit",type=int,default=10)
    p.add_argument("--seconds",type=int,default=420)
    p.add_argument("--offline",action="store_true")
    run(p.parse_args())
