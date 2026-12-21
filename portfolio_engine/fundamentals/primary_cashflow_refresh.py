"""Read-only primary cashflow refresh, starting with the reviewed MTS workbook.

A changed document is a new evidence candidate, never a silent update.
No quotes, provider news, fair value, forecasts or trade actions.
"""
from datetime import datetime, timezone, date
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile
import json
import requests
from openpyxl import load_workbook
from portfolio_engine.fundamentals.distribution_model import number
from portfolio_engine.fundamentals.shared_cashflow_research import residual_sensitivity,fmt

LEDGER=Path(__file__).with_name("mts_cashflow_evidence_2026_12_20.json")
EXPECTED="f64828308bc02129bc1fd3d7f540df82d71909f7b6a8e30322a5a1f86d1c5d92"
MAX_BYTES=25_000_000
FIELDS={"ocf":("M37","I37"),"ppe":("M43","I43"),"intangibles_ex_4g":("M44","I44"),
        "lease_principal":("M64","I64"),"bank_loans_change":("M27","I27")}

def download(url):
    p=urlsplit(url)
    if (p.scheme,p.hostname,p.port,p.username,p.password)!=("https","storage.ir.mts.ru",None,None,None):
        raise ValueError("Unapproved primary document destination")
    if p.query or p.fragment or not p.path.endswith(".xlsx"):
        raise ValueError("Unapproved primary document path")
    with requests.get(url,timeout=(8,20),stream=True,allow_redirects=False,
                      headers={"Accept":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               "User-Agent":"IssuerDisclosureResearch/1.0"}) as response:
        if response.status_code!=200: raise RuntimeError("Primary document unavailable")
        chunks=[]; total=0
        for chunk in response.iter_content(65536):
            total+=len(chunk)
            if total>MAX_BYTES: raise ValueError("Primary workbook size limit")
            chunks.append(chunk)
        return b"".join(chunks)

def verify_and_calculate(raw, ledger, today):
    if (ledger.get("research_only"),ledger.get("trading_enabled"),ledger.get("ticker"),
        ledger.get("unit"),ledger.get("period_end"),ledger.get("prior_period_end")) != (
        True,False,"MTSS","million RUB","2026-09-30","2025-09-30"):
        raise ValueError("Ledger scope mismatch")
    if ledger["source_sha256"]!=EXPECTED or sha256(raw).hexdigest()!=EXPECTED:
        raise ValueError("Source digest mismatch")
    if date.fromisoformat(ledger["period_end"])>today: raise ValueError("Future period")
    with ZipFile(BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist())>100_000_000: raise ValueError("Workbook unpacked size limit")
    wb=load_workbook(BytesIO(raw),read_only=True,data_only=True,keep_links=False)
    try:
        if ledger["sheet"]!="Отчет о движении ден. средств": raise ValueError("Worksheet mismatch")
        ws=wb[ledger["sheet"]]
        for cell,expected in ledger["headers"].items():
            if ws[cell].value!=expected: raise ValueError("Header mismatch")
        vals={}
        for metric,cells in FIELDS.items():
            entry=ledger["metrics"][metric]
            if tuple(entry["cells"])!=cells: raise ValueError("Cell identity mismatch")
            vals[metric]={}
            for side,cell in zip(("current","prior"),cells):
                actual=number(ws[cell].value)
                expected=number(entry[side])
                # openpyxl converts spreadsheet numbers to Python floats.
                if abs(actual-expected)>max(abs(expected)*number("0.000000000001"),number("0.000000001")):
                    raise ValueError("Cell value mismatch")
                vals[metric][side]=expected
    finally:
        wb.close()
    def pair(side):
        a,b=vals["ppe"][side],vals["intangibles_ex_4g"][side]
        if a>0 or b>0: raise ValueError("Purchase sign mismatch")
        return vals["ocf"][side],-a-b
    a,b=pair("current"); c,d=pair("prior")
    if vals["lease_principal"]["current"]>0: raise ValueError("Lease sign mismatch")
    return {"ticker":"MTSS","period_end":ledger["period_end"],"prior_period_end":ledger["prior_period_end"],
            "unit":ledger["unit"],"cash_definition":"consolidated OCF less PPE and intangible purchases excluding 4G licenses",
            "source_sha256":EXPECTED,"current_residual":fmt(a-b),"prior_residual":fmt(c-d),
            "change":fmt(a-b-c+d),"sensitivity":residual_sensitivity(a,b),
            "lease_principal_after_residual":fmt(a-b+vals["lease_principal"]["current"]),
            "scope_limitations":ledger["limitations"],"fair_value":None,"distributable_cash":None}

def build():
    raw_ledger=LEDGER.read_bytes()
    ledger=json.loads(raw_ledger)
    out={"status":"unavailable","ticker":"MTSS","checked_at":datetime.now(timezone.utc).isoformat(),
         "ledger_sha256":sha256(raw_ledger).hexdigest(),"financial_inputs_changed":False,
         "new_reporting_period":False,"model":None,"source_url":ledger["source_url"],
         "limitations":["One source adapter, not market-wide refresh.",
         "Only exact previously reviewed workbook bytes can be recalculated automatically.",
         "A changed file requires new period, identity, scope and row review; absence of a changed file does not establish absence of other reports."]}
    try:
        raw=download(ledger["source_url"])
        out["observed_source_sha256"]=sha256(raw).hexdigest()
        if out["observed_source_sha256"]!=EXPECTED:
            out["status"]="changed_document_requires_review"
            return out
        out["model"]=verify_and_calculate(raw,ledger,datetime.now(timezone.utc).date())
        out["status"]="reverified_unchanged_source_recalculated"
    except Exception as e:
        out["error_type"]=type(e).__name__
    return out
