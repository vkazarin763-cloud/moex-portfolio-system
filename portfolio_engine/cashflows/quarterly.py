"""Public quarterly discovery. Aggregator columns never become verified filings."""
import json
import re
import time
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import requests
from .queue import DATA
from .disclosure import clean, numeric


def groups():
    return list(map(json.loads,(DATA/"inventory-2025.jsonl").read_text().splitlines()))


def download(path,limit,selected=None):
    path.mkdir(exist_ok=True,parents=True)
    with requests.Session() as session:
        for g in groups():
            symbol=g["ticker"]
            if selected is not None and symbol not in selected:
                continue
            if not re.fullmatch("[A-Z0-9]+",symbol):
                raise ValueError("symbol")
            meta=path/(symbol+".json")
            if meta.exists():
                continue
            if limit<=0:
                break
            url=f"https://smart-lab.ru/q/{symbol}/f/q/MSFO/"
            time.sleep(1.5)
            limit-=1
            try:
                with session.get(url,timeout=(6,15),stream=True,allow_redirects=False) as response:
                    if response.status_code in (401,403,429):
                        print(symbol,response.status_code,flush=True)
                        break
                    info=dict(url=url,status=response.status_code)
                    if response.status_code==200:
                        raw=bytearray()
                        for block in response.iter_content(65536):
                            raw.extend(block)
                            if len(raw)>2000000:
                                raise ValueError("size")
                        (path/symbol).write_bytes(raw)
                        info["sha256"]=sha256(raw).hexdigest()
            except (requests.RequestException,ValueError) as exc:
                info=dict(url=url,status=type(exc).__name__)
            info["checked_at"]=datetime.now(timezone.utc).isoformat()
            meta.write_text(json.dumps(info))


if __name__=="__main__":
    import sys
    download(Path(sys.argv[1]),int(sys.argv[2]))
