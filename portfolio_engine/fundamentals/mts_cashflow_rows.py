"""Recover MTS cash investment rows from the exact previously reviewed workbook."""
import json,re
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from hashlib import sha256
from decimal import Decimal as D
from datetime import datetime,timezone

NS={"s":"http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
SHEET="Отчет о движении ден. средств"
EXPECTED="f64828308bc02129bc1fd3d7f540df82d71909f7b6a8e30322a5a1f86d1c5d92"
PATTERN=re.compile(r"основн\w+\s+средств|нематериальн\w+\s+актив|капитальн\w+\s+затрат|инвестиционн\w+\s+деятельност|аренд\w+|кредит\w+|займ\w+|процент\w+|финансов\w+\s+услуг",re.I)

def main():
    path=Path("focused_evidence/mts_databook.xlsx")
    if not path.exists(): path=Path("mts_databook.xlsx")
    raw=path.read_bytes()
    if sha256(raw).hexdigest()!=EXPECTED: raise ValueError("Workbook changed")
    with ZipFile(path) as z:
        if sum(x.file_size for x in z.infolist())>100_000_000: raise ValueError("Workbook limit")
        strings=[]
        if "xl/sharedStrings.xml" in z.namelist():
            strings=["".join(n.text or "" for n in si.iter("{"+NS["s"]+"}t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("s:si",NS)]
        wb=ET.fromstring(z.read("xl/workbook.xml"))
        rels=ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        targets={r.attrib["Id"]:r.attrib["Target"] for r in rels if r.attrib.get("TargetMode")!="External"}
        rid="{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        sheets=[s for s in wb.findall("s:sheets/s:sheet",NS) if s.get("name")==SHEET]
        if len(sheets)!=1: raise ValueError("Sheet mismatch")
        t=targets[sheets[0].get(rid)]
        member=t.lstrip("/") if t.startswith("/") else "xl/"+t
        if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml",member): raise ValueError("Invalid member")
        values={}
        formulas={}
        for c in ET.fromstring(z.read(member)).findall(".//s:sheetData/s:row/s:c",NS):
            v=c.findtext("s:v",default="",namespaces=NS)
            if c.get("t")=="s": v=strings[int(v)] if v else ""
            elif c.get("t")=="inlineStr": v="".join(n.text or "" for n in c.iter("{"+NS["s"]+"}t"))
            values[c.get("r")]=v
            formulas[c.get("r")]=c.find("s:f",NS) is not None
    if D(values["M37"])!=D("50123") or D(values["I37"])!=D("243949.1332827828"): raise ValueError("OCF anchor mismatch")
    if "операционной деятельности" not in values["B37"].lower(): raise ValueError("OCF label mismatch")
    headers={k:v for k,v in values.items() if re.fullmatch(r"[A-M][1-5]",k) and v}
    rows=[]
    for k,label in values.items():
        if not re.fullmatch(r"B\d+",k) or not PATTERN.search(label): continue
        n=k[1:]
        rows.append({"label_cell":k,"label":label,"current_cell":"M"+n,"current":values.get("M"+n),"prior_cell":"I"+n,"prior":values.get("I"+n),"cached_formula":formulas.get("M"+n,False)})
    out={"research_only":True,"trading_enabled":False,"ticker":"MTSS","source_sha256":EXPECTED,"sheet":SHEET,"headers":headers,"rows":rows,"status":"candidate_cash_rows_require_label_and_scope_review","limitations":["Original previously reviewed workbook bytes only; no recalculation or automatic capex promotion.","Group financial services included. Do not equate group OCF with telecom cash generation."]}
    Path("mts_cashflow_rows.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print("MTS_CASH_HEADERS",json.dumps(headers,ensure_ascii=False),flush=True)
    for r in rows: print("MTS_CASH_ROW",json.dumps(r,ensure_ascii=False),flush=True)
    print("MTS_CASH_COVERAGE",len(rows),flush=True)
if __name__=="__main__": main()
