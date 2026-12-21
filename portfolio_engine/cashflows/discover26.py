"""Resumable public disclosure search by issuer INN."""
import json
from pathlib import Path
import re
import time
from datetime import datetime, timezone
from ..data.mass_disclosure_candidates import scan
from .queue import DATA


def classify(doc):
    topic=(doc["section"]+" "+doc["title"]).lower().replace("ё","е")
    return bool(re.search(r"2026",topic) and re.search(r"мсфо|консолидирован|ifrs",topic)
                and re.search(r"промежут|полугод|месяц|квартал|30[. ]06|30[. ]09",topic))


def discover(path,limit):
    state=json.loads(path.read_text()) if path.exists() else {}
    for g in map(json.loads,(DATA/"inventory-2025.jsonl").read_text().splitlines()):
        if g["issuer"] in state:
            continue
        if limit<=0:
            return
        now=datetime.now(timezone.utc)
        record=scan(dict(issuer_key=g["issuer"],tickers=g["related"]),now)
        record.update(checked_at=now.isoformat(),eligible=False)
        for doc in record["documents"]:
            doc["interim_candidate"]=classify(doc)
        state[g["issuer"]]=record
        tmp=path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state,ensure_ascii=False,indent=1))
        tmp.replace(path)
        if record.get("http_error") in ("HTTP 401","HTTP 403","HTTP 429"):
            return
        limit-=1
        time.sleep(1.3)


if __name__=="__main__":
    import sys
    discover(Path(sys.argv[1]),int(sys.argv[2]))
