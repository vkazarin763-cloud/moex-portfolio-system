"""Common source adapter registry; preserves evidence grades."""
from portfolio_engine.fundamentals import primary_cashflow_refresh,x5_primary_refresh,ydex_primary_inventory

ADAPTERS={"MTSS":primary_cashflow_refresh.build,"X5":x5_primary_refresh.build,"YDEX":ydex_primary_inventory.build}
GRADES={"reverified_unchanged_source_recalculated":"same_period_source_reverified",
"unchanged_pdf_bytes_preliminary_ledger_recalculated":"preliminary_visual_review_pending",
"same_period_rows_reconciled_unit_review_pending":"preliminary_unit_review_pending"}

def build():
    rows={}
    for ticker,adapter in ADAPTERS.items():
        try:
            r=adapter()
            if r.get("ticker")!=ticker or r.get("financial_inputs_changed") is not False or r.get("new_reporting_period") is not False:
                raise ValueError("Adapter scope mismatch")
            rows[ticker]={"ticker":ticker,"status":r["status"],"evidence_grade":GRADES.get(r["status"],"withheld"),
                "model":r.get("model") if r["status"] in GRADES else None,
                "source_url":r.get("source_url"),"financial_inputs_changed":False,"new_reporting_period":False}
        except Exception as e:
            rows[ticker]={"ticker":ticker,"status":"unavailable","evidence_grade":"withheld","model":None,"error_type":type(e).__name__}
    return {"research_only":True,"trading_enabled":False,"rows":rows,"adapter_count":len(rows),
        "recalculated_count":sum(r["model"] is not None for r in rows.values()),"new_reporting_period_count":0}
