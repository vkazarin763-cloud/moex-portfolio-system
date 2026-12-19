"""Read-only current CBR observations, with effective dates and source hashes."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from decimal import Decimal
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
import json
import re
import xml.etree.ElementTree as ET
import requests

BASE="https://www.cbr.ru"
class Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables=[]; self.table=None; self.row=None; self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=="table": self.table=[]
        elif tag=="tr" and self.table is not None: self.row=[]
        elif tag in ("td","th") and self.row is not None: self.cell=[]
    def handle_data(self,data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self,tag):
        if tag in ("td","th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split())); self.cell=None
        elif tag=="tr" and self.row is not None:
            self.table.append(self.row); self.row=None
        elif tag=="table" and self.table is not None:
            self.tables.append(self.table); self.table=None

def number(s):
    v=Decimal(re.sub(r"\s+","",s).replace(",","."))
    if not v.is_finite() or v<=0: raise ValueError("Invalid numeric value")
    return v

def parsed_date(s):
    return datetime.strptime(s.strip(),"%d.%m.%Y").date()

def fetch(path,params=None):
    r=requests.get(BASE+path,params=params,timeout=30,allow_redirects=False)
    r.raise_for_status()
    if r.status_code!=200 or len(r.content)>5_000_000: raise ValueError("Unexpected response")
    return r

def record(metric,value,unit,day,r,now,kind):
    return {"metric":metric,"value":str(value),"unit":unit,"effective_date":day.isoformat(),
            "observed_at":now.isoformat(),"age_calendar_days":(now.date()-day).days,
            "source_url":r.url,"source_sha256":sha256(r.content).hexdigest(),"kind":kind}

def select_row(r,headers,today):
    p=Tables(); p.feed(r.text)
    eligible=[]
    for table in p.tables:
        if not any(len(row)==len(headers) and all(word.lower() in cell.lower() for word,cell in zip(headers,row)) for row in table):
            continue
        for row in table:
            if len(row)!=len(headers) or not re.fullmatch(r"\d{2}\.\d{2}\.\d{4}",row[0]): continue
            d=parsed_date(row[0])
            if d<=today: eligible.append((d,row))
    if not eligible: raise ValueError("Expected dated table absent")
    day=max(d for d,_ in eligible)
    latest=[row for d,row in eligible if d==day]
    if len(latest)!=1 or (today-day).days>7: raise ValueError("Stale or ambiguous table")
    return day,latest[0]

def build():
    now=datetime.now(ZoneInfo("Europe/Moscow"))
    today=now.date()
    rows=[]; errors=[]
    try:
        r=fetch("/scripts/XML_daily.asp",{"date_req":today.strftime("%d/%m/%Y")})
        root=ET.fromstring(r.content)
        if root.tag!="ValCurs": raise ValueError("Unexpected FX XML")
        day=parsed_date(root.attrib["Date"])
        if not 0<=(today-day).days<=7: raise ValueError("FX date stale or future")
        tmp=[]
        for code in ("USD","EUR","CNY"):
            matches=[x for x in root.findall("Valute") if x.findtext("CharCode")==code]
            if len(matches)!=1: raise ValueError("Missing or duplicate currency")
            x=matches[0]
            value=number(x.findtext("Value"))/number(x.findtext("Nominal"))
            tmp.append(record(code+"_RUB_official",value,"RUB per "+code,day,r,now,"official_reference_rate"))
        rows.extend(tmp)
    except Exception as e: errors.append({"source":"fx","error_type":type(e).__name__})
    params={"UniDbQuery.Posted":"True","UniDbQuery.From":(today-timedelta(days=7)).strftime("%d.%m.%Y"),"UniDbQuery.To":today.strftime("%d.%m.%Y")}
    try:
        r=fetch("/hd_base/KeyRate/",params)
        day,row=select_row(r,["Дата","Ставка"],today)
        value=number(row[1])
        if value>100: raise ValueError("Invalid key rate")
        rows.append(record("key_rate",value,"percent",day,r,now,"latest_published_rate_row"))
    except Exception as e: errors.append({"source":"key_rate","error_type":type(e).__name__})
    try:
        r=fetch("/hd_base/metall/metall_base_new/")
        day,row=select_row(r,["Дата","Золото","Серебро","Платина","Палладий"],today)
        tmp=[record(name,number(v),"RUB per gram",day,r,now,"official_accounting_price")
             for name,v in zip(("gold","silver","platinum","palladium"),row[1:])]
        rows.extend(tmp)
    except Exception as e: errors.append({"source":"metals","error_type":type(e).__name__})
    return {"research_only":True,"trading_enabled":False,"observed_at":now.isoformat(),
            "rows":rows,"errors":errors,"complete":len(rows)==8 and not errors,
            "limitations":["CBR reference values, not tradable quotes. Effective dates may differ; latest key rate row can precede weekends.",
              "No inflation, gas, fertilizer, base metals or oil feed yet. No causal inference or trading decisions."]}

if __name__=="__main__":
    d=build()
    Path("cbr_macro_snapshot.json").write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding="utf-8")
    for row in d["rows"]: print("CBR_ROW",row["metric"],row["value"],row["unit"],row["effective_date"])
    print("CBR_COVERAGE",len(d["rows"]),json.dumps(d["errors"]))
    if not d["complete"]: raise SystemExit("Incomplete macro snapshot; no stale-value fallback")
