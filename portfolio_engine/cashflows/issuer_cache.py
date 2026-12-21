"""Fetch only the public issuer sources referenced in the project evidence."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import time
import requests

ROOT=Path(__file__).resolve().parents[1]/"fundamentals"


def fetch(root):
    root.mkdir(exist_ok=True,parents=True)
    evidence=json.loads((ROOT/"priority_sector_evidence_2026_12_20.json").read_text())
    x5=json.loads((ROOT/"x5_consolidated_cashflow_2026_06_30.json").read_text())
    yd=json.loads((ROOT/"ydex_cashflow_evidence_2026_12_20.json").read_text())
    urls={k:v["url"] for k,v in x5["sources"].items()}
    urls.update(RUAL=next(r["source_url"] for r in evidence["rows"] if r["ticker"]=="RUAL"),
                enindex="https://www.x5.ru/en/investors/financial-statements/",YDEX=yd["source_url"])
    for key,url in urls.items():
        path=root/key
        if path.exists():
            continue
        if not re.match(r"https://(?:www\.x5\.ru|rusal\.ru|ir\.yandex\.ru)/",url):
            raise ValueError("issuer host")
        time.sleep(1.2)
        with requests.get(url,timeout=(8,25),stream=True,allow_redirects=False) as response:
            if response.status_code!=200:
                raise RuntimeError(str(response.status_code))
            raw=bytearray()
            for chunk in response.iter_content(65536):
                raw.extend(chunk)
                if len(raw)>35_000_000:
                    raise ValueError("size")
        path.with_suffix(".json").write_text(json.dumps(dict(url=url,sha256=sha256(raw).hexdigest(),
            retrieved_at=datetime.now(timezone.utc).isoformat())))
        path.write_bytes(raw)


def release(root):
    meta=json.loads((root/"YDEX.json").read_text())
    raw=(root/"YDEX").read_bytes()
    if meta["sha256"]!=sha256(raw).hexdigest():
        raise ValueError("release revision")
    html=raw.decode()
    match=re.findall(r'<span class="date date_color_black">(\d{1,2}) октября (2026)</span>',html)
    if len(match)!=1 or "MOEX: YDEX" not in html or "за третий квартал 2026 года" not in html:
        raise ValueError("release identity")
    return dict(meta,ticker="YDEX",release_date=f"2026-10-{int(match[0][0]):02d}",
                period_end="2026-09-30",eligible=False,kind="issuer release, not filing timestamp")


if __name__=="__main__":
    import sys
    root=Path(sys.argv[1])
    fetch(root)
    print(json.dumps(release(root),indent=2))
