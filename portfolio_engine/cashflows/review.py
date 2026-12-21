"""Prepare non-executable review packets from same-report comparative columns."""
import json
import re
from pathlib import Path
from .annual import compare
from .disclosure import Cache, parse_if
from .statements import pdf_pages, ifrs, normalized


def packet(row,cache,evidence):
    raw,meta=cache.read(row["document"])
    digest,pages=pdf_pages(raw)
    if meta!=row["archive"] or digest!=row["pdf_sha256"]:
        raise ValueError("revision changed")
    p=ifrs(pages,row["group_name"],row["year"])
    if any(p[k]!=v for k,v in row["primary"].items()):
        raise ValueError("original calculation changed")
    table,source=cache.read(row["table_source"]["url"])
    if source!=row["table_source"]:
        raise ValueError("table changed")
    current,old=parse_if(table.decode(),row["ticker"],"msfo",row["year"])
    checks={}
    for obs,k in [(current,"cfo"),(old,"previous_cfo")]:
        checks[obs["year"]]=compare(dict(currency=p["currency"],scale=p["scale"],value=str(p[k])),
                                    obs["metrics"].get("cfo"))
    scope_pages=[i for i,page in enumerate(pages,1)
                 if re.search(r"дочерн.{1,55}(?:групп|компани|обществ|организаци)",normalized(page))]
    match={o["published_at"] for o in evidence
           if o.get("document_sha256")==digest and o.get("issuer_key")==row["issuer"]
           and o.get("period_end")==row["period_end"] and o.get("published_at")}
    return dict(scope_review_pages=scope_pages,publication_candidates=sorted(match),ticker=row["ticker"],issuer_key=row["issuer"],approved=False,eligible=False,
                accounting_basis="IFRS_GROUP_FY_CANDIDATE",published=None,source=meta,
                pdf_sha256=digest,year=row["year"],previous_year=row["year"]-1,
                table=source,comparison=checks,primary=p,perimeter_verified=False,
                blockers=["publication","perimeter","restatement_review","freshness","independent_review"])


if __name__=="__main__":
    import sys
    cache=Cache(Path(sys.argv[1]),offline=True)
    evidence=json.loads(Path("docs/portfolio/data/issuer_metrics.json").read_text())["observations"]
    for row in json.loads(Path("docs/portfolio/data/annual.json").read_text())["records"]:
        if row["standard"]=="msfo" and "primary" in row:
            print(json.dumps(packet(row,cache,evidence),ensure_ascii=False))
