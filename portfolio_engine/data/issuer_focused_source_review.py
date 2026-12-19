"""Focused source extraction; preserve raw coordinates and do not update financial baseline."""
import json
import re
import hashlib
import subprocess
from pathlib import Path
from urllib.parse import urljoin,urlsplit
from zipfile import ZipFile
from xml.etree import ElementTree as ET
import requests

ROOT=Path("focused_evidence")
X5_HASH="6e1e78c616291d7090fae77c3ce176662d87cfa7674a96d7f58d81415c203a09"
MTS_URL="https://storage.ir.mts.ru/mts-ir/images/documents/results/Финансовые и операционные результаты 3 кв. 2026.xlsx"
LABEL=re.compile(r"выручк|чист(?:ая|ой|ую)\s+прибыл|прибыл[ьи]\s+за\s+период|операционн\w+\s+прибыл|финансов\w+\s+(?:расход|доход)|процентн\w+\s+расход|чист\w+\s+долг|oibda|ebitda|операционн\w+\s+деятельност|revenue|net income|profit for the period|operating profit|finance costs|interest expense",re.I)
HEADER=re.compile(r"9М\s*202[56]|9M\s*202[56]|девять месяцев|30\s+сентября|млн\s+руб|млрд\s+руб|IFRS\s*\)?\s*16|202[56]",re.I)
NS={"s":"http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
def digest(b): return hashlib.sha256(b).hexdigest()

def x5():
    p=Path("previous/primary_documents/x5_q3_release/source.pdf")
    raw=p.read_bytes()
    if digest(raw)!=X5_HASH: raise ValueError("Unexpected archived PDF hash")
    text=subprocess.run(["pdftotext","-layout",str(p),"-"],check=True,capture_output=True,timeout=60).stdout.decode("utf-8")
    (ROOT/"x5_full_layout.txt").write_text(text,encoding="utf-8")
    pages=[]
    for page,block in enumerate(text.split("\f"),1):
        lines=block.splitlines()
        # Prefer actual table rows with at least two separated numeric groups.
        rows=[{"line":i+1,"text":s.strip()[:500]} for i,s in enumerate(lines)
              if LABEL.search(s) and len(re.findall(r"\s{2,}[\(\-]?\d",s))>=2]
        if not rows: continue
        headers=[{"line":i+1,"text":s.strip()[:500]} for i,s in enumerate(lines)
                 if HEADER.search(s) and ("2026" in s or "2025" in s or "16" in s)][:10]
        pages.append({"page":page,"headers":headers,"rows":rows[:20]})
    for p in pages:
        print("X5_TABLE",json.dumps(p,ensure_ascii=False))
        subprocess.run(["pdftoppm","-f",str(p["page"]),"-l",str(p["page"]),"-r","125","-png","-singlefile",str(Path("previous/primary_documents/x5_q3_release/source.pdf")),str(ROOT/f"x5_page_{p['page']}")],check=True,capture_output=True,timeout=45)
    return {"status":"layout_extracted_visual_review_pending","source_sha256":X5_HASH,"pages":pages}

def fetch_mts():
    url=MTS_URL
    with requests.Session() as s:
        for _ in range(4):
            p=urlsplit(url)
            if p.scheme!="https" or p.hostname not in {"storage.ir.mts.ru","ir.mts.ru"} or p.username or p.password or p.port not in (None,443):
                raise ValueError("Non-allowlisted URL")
            with s.get(url,timeout=(10,25),stream=True,allow_redirects=False) as r:
                if r.status_code in (301,302,303,307,308):
                    url=urljoin(url,r.headers.get("Location","")); continue
                if r.status_code!=200: raise RuntimeError("HTTP "+str(r.status_code))
                chunks=[]; total=0
                for chunk in r.iter_content(65536):
                    total+=len(chunk)
                    if total>20_000_000: raise ValueError("Workbook too large")
                    chunks.append(chunk)
                return url,b"".join(chunks)
        raise ValueError("Redirect limit")

def mts():
    url,raw=fetch_mts()
    path=ROOT/"mts_databook.xlsx"
    path.write_bytes(raw)
    sheets=[]
    with ZipFile(path) as z:
        if sum(x.file_size for x in z.infolist())>100_000_000: raise ValueError("Uncompressed workbook limit")
        if "xl/workbook.xml" not in z.namelist(): raise ValueError("Not an XLSX workbook")
        strings=[]
        if "xl/sharedStrings.xml" in z.namelist():
            strings=["".join(n.text or "" for n in si.iter("{"+NS["s"]+"}t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("s:si",NS)]
        wb=ET.fromstring(z.read("xl/workbook.xml"))
        rels=ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        targets={r.attrib["Id"]:r.attrib["Target"] for r in rels if r.attrib.get("TargetMode")!="External"}
        rid="{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        for sheet in wb.findall("s:sheets/s:sheet",NS):
            target=targets.get(sheet.get(rid))
            if not target: continue
            member=target.lstrip("/") if target.startswith("/") else "xl/"+target
            if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml",member): continue
            xml=ET.fromstring(z.read(member))
            matched=[]; headers=[]; rows=[]
            for row in xml.findall("s:sheetData/s:row",NS):
                cells=[]
                for c in row.findall("s:c",NS):
                    v=c.findtext("s:v",default="",namespaces=NS)
                    if c.get("t")=="s": v=strings[int(v)] if v else ""
                    elif c.get("t")=="inlineStr": v="".join(n.text or "" for n in c.iter("{"+NS["s"]+"}t"))
                    if not v: continue
                    cells.append({"cell":c.get("r"),"value":v[:180],"formula_cached":c.find("s:f",NS) is not None})
                if not cells: continue
                row_data={"row":row.get("r"),"cells":cells[:40]}
                joined=" ".join(c["value"] for c in cells)
                if len(headers)<12 and (len(rows)<5 or HEADER.search(joined)): headers.append(row_data)
                rows.append(row_data)
                if LABEL.search(joined) and len(matched)<20: matched.append(row_data)
            info={"sheet":sheet.get("name"),"member":member,"header_candidates":headers,"row_candidates":matched}
            sheets.append(info)
            print("MTS_SHEET",json.dumps({"sheet":info["sheet"],"matching_rows":len(matched)},ensure_ascii=False))
            if matched and len([s for s in sheets if s["row_candidates"]])<=4:
                print("MTS_ROWS",json.dumps({"sheet":info["sheet"],"headers":headers[:6],"rows":matched[:8]},ensure_ascii=False))
    return {"status":"workbook_cells_extracted_review_pending","source_url":url,"sha256":digest(raw),"sheets":sheets}

def main():
    ROOT.mkdir(exist_ok=True)
    results={}
    for name,fn in [("X5",x5),("MTSS",mts)]:
        try: results[name]=fn()
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,requests.RequestException,ET.ParseError,KeyError,IndexError) as e:
            results[name]={"status":"unavailable","error_type":type(e).__name__}
        print("FOCUSED_SOURCE",name,results[name]["status"],results[name].get("sha256",results[name].get("source_sha256","")),results[name].get("error_type",""))
    (ROOT/"focused_source_review.json").write_text(json.dumps({"research_only":True,"trading_enabled":False,"financial_baseline_updated":False,"prior_pdf_run":50513201692,"results":results,"limitations":["X5 text and page images require visual review; MTS cell coordinates and cached formula values require header/unit validation. No metric promotion." ]},ensure_ascii=False,indent=2),encoding="utf-8")
    if all(r["status"]=="unavailable" for r in results.values()): raise SystemExit("No usable source")
if __name__=="__main__":
    main()
