"""Bounded collection of official supplemental financial workbook evidence."""
import json,io,zipfile
from pathlib import Path
from hashlib import sha256
import requests
from openpyxl import load_workbook
SOURCES={
 "RTKM":"https://www.company.rt.ru/upload/protected/iblock/53e/nv0w9hjq8mamtpnnzdrka69ust06urfk/Financial_Operational_Data_3Q2026_.xlsx",
 "MOEX":"https://www.moex.com/media/ifrs-databook-3q-2026-rus.xlsx"}
TERMS=("выруч","себестоим","расход","долг","марж","oibda","ebitda","комиссион","процент","денежн","сегмент","revenue","cost","debt","segment")
def collect(t,url):
    with requests.get(url,stream=True,timeout=(8,30),allow_redirects=False) as r:
        if r.status_code!=200: raise ValueError("HTTP "+str(r.status_code))
        raw=bytearray()
        for c in r.iter_content(65536):
            raw.extend(c)
            if len(raw)>25000000: raise ValueError("Download limit")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(x.file_size for x in z.infolist())>100000000: raise ValueError("Archive limit")
    w=load_workbook(io.BytesIO(raw),read_only=True,data_only=True,keep_links=False)
    sheets=[]
    try:
        for s in w.worksheets[:35]:
            rows=[]
            for idx,row in enumerate(s.iter_rows(max_row=min(s.max_row or 300,300),max_col=min(s.max_column or 120,120),values_only=True),1):
                vals=[str(x)[:300] if x is not None else "" for x in row]
                if idx<=8 or s.title in {"PL","BS","CF","Non IFRS","Segments"} or any(k in " ".join(vals[:6]).lower() for k in TERMS):
                    rows.append({"row":idx,"cells":vals})
            sheets.append({"sheet":s.title,"rows":rows[:180]})
    finally: w.close()
    return {"ticker":t,"url":url,"sha256":sha256(raw).hexdigest(),"status":"candidate_workbook_rows","sheets":sheets}
def main():
    rows=[]
    for t,u in SOURCES.items():
        try: r=collect(t,u)
        except (ValueError,zipfile.BadZipFile,requests.RequestException,KeyError,OSError) as e:
            r={"ticker":t,"url":u,"status":"unavailable","error":str(e)[:100]}
        rows.append(r)
        print("SUPPLEMENTAL_WORKBOOK",json.dumps({k:v for k,v in r.items() if k!="sheets"}),flush=True)
        for s in r.get("sheets",[]):
            if t=="RTKM" and s["sheet"] in {"PL","BS","CF","Non IFRS","Segments"}:
                header=next((x for x in s["rows"][:8] if "9m26" in [v.lower().strip() for v in x["cells"]]),None)
                if header:
                    cols=[i for i,v in enumerate(header["cells"]) if v.lower().strip() in {"9m25","2025","9m26"}]
                    print("SUPPLEMENTAL_CURRENT",t,json.dumps({"sheet":s["sheet"],"columns":[header["cells"][i] for i in cols],"unit_header":header["cells"][:4],"rows":[{"row":x["row"],"label":x["cells"][:3],"values":[x["cells"][i] for i in cols]} for x in s["rows"] if x["row"]>header["row"] and any(x["cells"][:3])]},ensure_ascii=False),flush=True)
                else: print("SUPPLEMENTAL_HEADER_MISSING",t,s["sheet"],flush=True)
    Path("supplemental_workbook_evidence.json").write_text(json.dumps({"research_only":True,"trading_enabled":False,"financial_inputs_changed":False,"rows":rows},ensure_ascii=False,indent=2),encoding="utf-8")
    if not any(r["status"]=="candidate_workbook_rows" for r in rows): raise SystemExit("No workbook evidence")
if __name__=="__main__": main()
