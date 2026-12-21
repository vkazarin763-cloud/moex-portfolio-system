"""Parse correctly aligned quarter columns. Do not annualize sparse or cumulative rows."""
from .quarterly import groups
from .disclosure import clean, numeric, UNITS
from pathlib import Path
from hashlib import sha256
import re
import json

FIELDS={"revenue":"revenue","net_income":"profit","ocf":"cfo","capex":"capex",
        "fcf":"provider_fcf","assets":"assets","net_assets":"net_assets",
        "debt":"debt","cash":"cash","net_debt":"net_debt","liabilities":"liabilities","equity":"equity"}


def parse(html,symbol):
    titles=re.findall(r"<h1>(.*?)</h1>",html,re.S)
    suffix=f" ({symbol}): квартальные финансовые отчеты МСФО"
    if len(titles)!=1 or not clean(titles[0]).endswith(suffix):
        raise ValueError("issuer or standard")
    name=clean(titles[0])[:-len(suffix)]
    headers=re.findall(r'<tr class="header_row">(.*?)</tr>',html,re.S)
    if len(headers)!=1:
        raise ValueError("header")
    def cols(row):
        return re.findall(r"<td\b[^>]*>(.*?)</td>",row,re.S)
    header=cols(headers[0])
    periods=[clean(c) for c in header[1:-2]]
    if not periods or periods!=sorted(set(periods)) or not all(re.fullmatch("20[0-9]{2}Q[1-4]",q) for q in periods):
        raise ValueError("quarters")
    results={q:dict(metrics={}) for q in periods if q.startswith("2026")}
    seen=set()
    for field,body in re.findall(r'<tr field="(\w+)">(.*?)</tr>',html,re.S):
        if field not in (*FIELDS,"date","report_url","currency"):
            continue
        if field in seen:
            raise ValueError("duplicate field")
        seen.add(field)
        cells=cols(body)
        if len(cells)!=len(header):
            continue
        for period,cell in zip(periods,cells[1:-2]):
            if period not in results:
                continue
            row=results[period]
            v=clean(cell)
            if field=="report_url":
                links=re.findall('href="(https://[^"]+)"',cell)
                if len(links)==1 and len(links[0])<600 and "?" not in links[0].split("Fileid=")[-1]:
                    row["candidate"]=links[0]
            elif field=="date" and re.fullmatch(r"\d\d\.\d\d\.2026",v):
                row["provider_date"]=v
            elif field=="currency":
                row["currency"]=v
            elif field in FIELDS:
                units=[u for u in UNITS if f"<span>{u}</span>" in body.partition("<td")[0]]
                val=numeric(v)
                if len(units)==1 and val is not None:
                    cur,scale=UNITS[units[0]]
                    row["metrics"][FIELDS[field]]=dict(value=str(val),currency=cur,scale=scale,method=field)
    for row in results.values():
        row["metrics"]={k:v for k,v in row["metrics"].items() if v["currency"]==row.get("currency")}
    return dict(name=name,quarters=results)


def index(path):
    for g in groups():
        symbol=g["ticker"]
        out=dict(issuer=g["issuer"],ticker=symbol,eligible=False,standard="IFRS candidate")
        try:
            meta=json.loads((path/(symbol+".json")).read_text())
            out["source"]=meta
            if meta["status"]!=200:
                raise ValueError("source unavailable")
            raw=(path/symbol).read_bytes()
            if sha256(raw).hexdigest()!=meta["sha256"]:
                raise ValueError("revision")
            out.update(parse(raw.decode(),symbol))
        except FileNotFoundError:
            out["blocked"]="pending"
        except ValueError as exc:
            out["blocked"]=str(exc)
        yield out


if __name__=="__main__":
    import sys
    for row in index(Path(sys.argv[1])):
        print(json.dumps(row,ensure_ascii=False))
