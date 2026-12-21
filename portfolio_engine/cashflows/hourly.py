"""One bounded public worker. A separate job persists only its JSON result."""
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from time import monotonic
from tempfile import TemporaryDirectory
import sys
import requests
from .quarterly import download
from .quarter_index import index
from .reprocess import jobs, examine, aliases, VERSION, Cache, ERRORS, reason, write
from .feed import packets
from .bulk import MODEL
from hashlib import sha256


def stale(rows,now):
    return [r["ticker"] for r in rows if now-datetime.fromisoformat(r.get("last_failed_check",r["source"])["checked_at"])>=timedelta(days=14)]


def run(path,folder,limit=10):
    data=json.loads(path.read_text())
    rows,state=data["index"],data["progress"]
    now=datetime.now(timezone.utc)
    selected=stale(rows,now)[:10]
    if selected:
        with TemporaryDirectory() as tmp:
            download(Path(tmp),len(selected),set(selected))
            fresh={g["ticker"]:g for g in index(Path(tmp)) if g.get("blocked")!="pending"}
            for i,r in enumerate(rows):
                new=fresh.get(r["ticker"])
                if not new:
                    continue
                if "quarters" in new:
                    rows[i]=new
                else:
                    r["last_failed_check"]=new["source"]
        write(path,data)
    cache=Cache(folder)
    names=aliases(rows)
    start=monotonic()
    count=0
    for key,task in jobs(rows,state):
        if count>=limit or cache.disabled or monotonic()-start>420:
            break
        old=state.get(key,{})
        try:
            try:
                r=examine(task,cache,names,folder)
            except FileNotFoundError as e:
                if Path(e.filename).name!="rus.traineddata":
                    raise
                response=requests.get("https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/rus.traineddata",timeout=30)
                response.raise_for_status()
                if sha256(response.content).hexdigest()!=MODEL:
                    raise ValueError("model digest")
                (folder/"rus.traineddata").write_bytes(response.content)
                r=examine(task,cache,names,folder)
        except ERRORS as exc:
            r=dict(version=VERSION,ticker=task["ticker"],issuer=task["issuer"],lane=task["lane"],
                   url=task["url"],eligible=False,approved=False,error=reason(exc),
                   retry=reason(exc) not in ("HTTP 404","archive revision","PDF revision"))
        state[key]=dict(r,attempts=old.get("attempts",0)+1)
        count+=1
        data["ttm"]=list(packets(state))
        write(path,data)
    print("Processed",count)


if __name__=="__main__":
    run(Path(sys.argv[1]),Path(sys.argv[2]))
