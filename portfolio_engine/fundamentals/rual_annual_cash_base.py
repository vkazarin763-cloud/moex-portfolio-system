"""Rusal annual cash evidence, financing interest classified separately."""
from portfolio_engine.fundamentals.annual_cash_scenarios import fmt
from decimal import Decimal as D
def build():
    # FY2025 p10,15,16; H1 2026 p6,11,12. PDF layout review, visual pending.
    rows=[(14812,1053,1775,855,99,1676,1477),(7520,748,960,472,72,888,707),(8338,1230,523,407,123,400,652)]
    fields=("revenue","adjusted_ebitda","cash_before_tax","financing_interest","cash_tax","reported_ocf","cash_purchases")
    a,p,c=[dict(zip(fields,map(D,r))) for r in rows]
    for r in (a,p,c):
        if r["cash_before_tax"]-r["cash_tax"]!=r["reported_ocf"]: raise ValueError("OCF bridge")
    t={k:a[k]+c[k]-p[k] for k in fields}
    def show(r):
        return {**{k:fmt(v) for k,v in r.items()},"residual_after_purchases_and_interest":fmt(r["reported_ocf"]-r["cash_purchases"]-r["financing_interest"])}
    return {"ticker":"RUAL","unit":"million USD","basis_period_end":"2026-06-30","source_status":"pdf_layout_text_visual_pending",
      "source_sha256":["cb5fa00e92aefd4ea9c95557882afc00494660353226b0f609932c2e1df4afcb","ed41b6b0443214c2f4f507631cb09e21ae53458d84089f5c7296a51d246ac481"],
      "source_run":50625776201,"actuals":{"annual":show(a),"prior_interim":show(p),"current_interim":show(c),"ttm":show(t)},
      "forecast_status":"withheld_missing_lease_and_financing_scope","missing_inputs":["lease principal classification","debt refinancing schedule","comparable net interest swap treatment","going concern assessment"],
      "promotion_allowed":False,"fair_value":None,"investment_signal":None}
