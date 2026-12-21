"""Generate review-only TTM from matched filing columns, never from aggregator metrics."""
from datetime import datetime, timezone
from .rolling import rolling, attach


def packets(state):
    annual={r["issuer"]:r for r in state.values() if r.get("year")==2025 and r.get("months")==12}
    for r in state.values():
        a=annual.get(r["issuer"])
        if not a or r.get("year")!=2026 or any(x.get("issues") or "ocr" in x for x in (a,r)):
            continue
        for field in ("revenue","profit","cfo"):
            cur=r["observations"].get(field)
            old=a["observations"].get(field)
            if not cur or not old or "prior" not in cur or cur.get("label")!=old.get("label"):
                continue
            inputs=[]
            for src,v,year,month,col in [(a,old,2025,12,"value"),(r,cur,2026,r["months"],"value"),
                                         (r,cur,2025,r["months"],"prior")]:
                inputs.append(dict(issuer_key=r["issuer"],scope="provisional group "+r["ticker"],
                    method=cur["label"],currency=v["currency"],scale=v["scale"],standard="IFRS",
                    source=src["source"],start=f"{year}-01-01",
                    end=f"{year}-"+{3:"03-31",6:"06-30",9:"09-30",12:"12-31"}[month],
                    values={field:v[col]}))
            try:
                yield rolling(*inputs,datetime.now(timezone.utc))
            except ValueError:
                continue


def reviewed_rows(inputs,now):
    rows=dict(inputs.get("rows",{}))
    for ticker,packet in inputs.get("reviewed_packets",{}).items():
        if ticker not in rows:
            continue
        try:
            if "rolling_packet" in rows[ticker] or packet.get("approved") is not True:
                raise ValueError("ambiguous or unapproved feed")
            rows[ticker]=attach(rows[ticker],packet,now)
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
            rows[ticker]={"approved":False}
    return rows
