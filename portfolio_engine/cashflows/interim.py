"""Reconcile 2026 interim evidence against issuer PDFs and the annual inventory."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from .disclosure import roster, clean
from .queue import DATA
from .rolling import rolling
from .statements import pdf_pages, normalized, columns


def read(root,key):
    meta=json.loads((root/(key+".json")).read_text())
    digest,pages=pdf_pages((root/key).read_bytes())
    if meta["sha256"]!=digest:
        raise ValueError("PDF mismatch")
    return meta,pages


def pair(page,label):
    lines=[line.strip() for line in page.splitlines() if normalized(line).startswith(label) and re.search(r"\d\)?$",line.strip())]
    if len(lines)!=1:
        raise ValueError(label)
    return columns(lines[0],2)


def build(ticker,unit,method,annual,interim,values):
    rows=[]
    for year,month,source,v in zip((2025,2026,2025),("12-31","06-30","06-30"),
                                    (annual,interim,interim),values):
        rows.append(dict(issuer_key=roster()[ticker]["issuer_key"],scope=ticker+" group candidate",
                         standard="IFRS",currency=unit,scale=6,method=method,source=source,
                         start=f"{year}-01-01",end=f"{year}-{month}",values=v))
    return dict(rolling(*rows,datetime.now(timezone.utc)),ticker=ticker,
                perimeter_verified=False,publication_version_verified=False)


def x5(root):
    index=(root/"enindex").read_bytes()
    reports=[]
    values=[]
    for key,n,header,years in [("annual",11,"year ended 31 december 2025","2025 2024"),
                                ("interim",7,"six months ended 30 june 2026","2026 2025")]:
        meta,pages=read(root,key)
        page=pages[n-1]
        h=normalized(page)[:450]
        if header not in h or "millions of russian roubles" not in h or years not in h:
            raise ValueError("X5 header")
        dates={d for tr in re.findall("<tr.*?</tr>",index.decode(),re.S) if 'href="'+meta["url"]+'"' in tr
               for d in re.findall(r"\b\d\d\.\d\d\.\d\d\b",clean(tr))}
        if len(dates)!=1:
            raise ValueError("archive date")
        meta.update(page=n,archive_date=datetime.strptime(dates.pop(),"%d.%m.%y").date().isoformat(),
                    index_url="https://www.x5.ru/en/investors/financial-statements/",
                    index_sha256=sha256(index).hexdigest())
        reports.append(meta)
        labels=["net cash from operating activities","right-of-use assets" if key=="annual" else "associated with right-of-use assets",
                "purchase of other intangible assets","payments of the principal portion of lease liabilities"]
        pairs=[pair(page,l) for l in labels]
        for j in range(1 if key=="annual" else 2):
            values.append(dict(zip(("cfo","ppe","intangibles","lease_principal"),
                                   [v[j] if i==0 else -v[j] for i,v in enumerate(pairs)])))
    result=build("X5","RUB","PPE including initial ROU costs + intangibles, before lease principal",*reports,values)
    v=result["values"]
    result["after_lease_proxy"]=int(v["fcf"])-int(v["lease_principal"])
    return result


def rual(root):
    meta,pages=read(root,"RUAL")
    reference=json.loads((Path(__file__).resolve().parents[1]/"fundamentals/priority_sector_evidence_2026_12_20.json").read_text())
    if not any(r["ticker"]=="RUAL" and r["source_sha256"]==meta["sha256"] for r in reference["rows"]):
        raise ValueError("unrecognized revision")
    meta.update(pages=[11,12])
    for page in pages[10:12]:
        h=normalized(page)[:350]
        if not all(x in h for x in ("русал","консолидированный","шесть месяцев","30 июня","2026 г. 2025 г.","млн долл. сша млн долл. сша")):
            raise ValueError("interim header")
    a=next(r for r in json.loads((DATA/"annual.json").read_text())["records"]
           if r["ticker"]=="RUAL" and r["standard"]=="msfo")
    p=a["primary"]
    if (p["currency"],p["scale"])!=("USD",6):
        raise ValueError("annual units")
    vals=[dict(cfo=p["cfo"],ppe=-p["signed_purchases"]["ppe"],intangibles=-p["signed_purchases"]["intangibles"])]
    cfo=pair(pages[10].split("Чистый приток денежных средств от операционной")[-1],"деятельности")
    ppe=pair(pages[11],"приобретение объектов основных средств")
    ia=pair(pages[11],"приобретение нематериальных активов")
    vals.extend(dict(cfo=c,ppe=-b,intangibles=-i) for c,b,i in zip(cfo,ppe,ia))
    return build("RUAL","USD","PPE + intangibles",dict(a["archive"],pdf_sha256=a["pdf_sha256"],pages=[15,16]),meta,vals)


if __name__=="__main__":
    import sys
    root=Path(sys.argv[1])
    print(json.dumps([x5(root),rual(root)],ensure_ascii=False,indent=2))
