import hashlib,json,sys,zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from model import baseline,require,labels,scenario

def audit(path):
    require(hashlib.sha256(Path(path).read_bytes()).hexdigest()=="b33d0c24e6b2ded14301162cfa8137c019cb010108c52eb7b4746adfc8d08c00")
    with zipfile.ZipFile(path) as z:
        def get(name):
            key=name+".json"
            require(z.namelist().count(key)==1 and z.getinfo(key).file_size<12000000)
            return json.loads(z.read(key))
        rows=get("finam-preliminary-screen")["rows"]
        h=get("experimental-hypotheses")["rows"]
        pre=get("experimental-preflight")
        book=get("experimental-paper")["book"]
        journal=get("experimental-trade-journal")
        ins=get("experimental-instrument-probe")["rows"]
    actual={r["issuer_key"]:r["hypothesis"] for r in h}
    require(len(actual)==len(h)==len(rows)==217 and actual=={r["issuer_key"]:baseline(r) for r in rows})
    print("CUT",datetime.fromisoformat(pre["observed_at"]).isoformat())
    for key in ("LONG_RESEARCH","SHORT_RESEARCH","WATCH","INSUFFICIENT"):
        print("BASE",key,sum(v==key for v in actual.values()))
    loss=[r for r in rows if (r.get("metrics",{}).get("net_income") or 0)<0]
    print("LOSS",len(loss),"negative_ROE",sum(r.get("profitability")=="negative" for r in loss),
          "negative_cash",sum(r.get("cash_flow_sign")=="negative" for r in loss),
          "missing_cash",sum("cash_flow_sign" not in r for r in loss),
          "relative_pe",sum("relative_pe" in r for r in loss))
    print("SCREEN",len([r for r in rows if "relative_pe" in r]),"unknown_period",sum("reporting_period_unknown" in r["reasons"] for r in rows),
          "unresolved",sum("share_class_basis_unresolved" in r["reasons"] for r in rows))
    for key in ("financial","weak","combined","conditional"):
        print("COVER",key,sum(labels(r,pre["observed_at"])[key] is not None for r in rows))
    require(not journal["closed_trades"] and len(book["fills"])==len(book["positions"])==len(journal["open_positions"]))
    require(len({f["ticker"] for f in book["fills"]})==len(book["fills"]))
    for f in book["fills"]:
        require(f.get("action","open")=="open" and type(f["qty"]) is int and f["qty"]!=0)
        require(book["positions"][f["ticker"]]["qty"]==f["qty"])
        side="LONG" if f["qty"]>0 else "SHORT"
        require(f.get("direction",side)==side)
    print("SCREEN legacy_direction",sum("direction" not in f for f in book["fills"]),
          "loss_positive_cash",sum(r.get("cash_flow_sign")=="positive" for r in loss),
          "all_negative_cash",sum(r.get("cash_flow_sign")=="negative" for r in rows),
          "negative_profitability",sum(r.get("profitability")=="negative" for r in rows))
    meta={r["ticker"]:r for r in ins}
    for side in ("LONG","SHORT"):
        subset=[r for r in pre["rows"] if r["hypothesis"]==side+"_RESEARCH"]
        print("GATES",side,len(subset),"bank_group",sum(r.get("gics")==40 and baseline(r)==side+"_RESEARCH" for r in rows),
              "matched_held",sum(r["ticker"] in book["positions"] and (book["positions"][r["ticker"]]["qty"]<0)==(side=="SHORT") for r in subset))
        print("GATES",side,"short_model",sum(r["short_model_pass"] is True for r in subset),"broker_identity",sum(r["broker_identity_pass"] is True for r in subset))
        flags=Counter(k for r in subset for k in r["blocked"])
        for k in ("broker_direction_unconfirmed","short_risk_parameters_missing","broker_at_stale_at_fill",
                  "actual_borrow_availability_and_cost_unverified","fresh_two_sided_quote_missing",
                  "independent_direction_review_pending","nonqualified_eligibility_pending","news_snapshot_not_clear","analyst_missing"):
            print("REASON",side,k,flags[k])
        if side=="SHORT":
            av=[(meta.get(r["ticker"],{}).get("shortable") or {}).get("value") for r in subset]
            print("DIRECTION",*(av.count(v) for v in ("AVAILABLE","NOT_AVAILABLE",None)),
                  "other",sum(v not in ("AVAILABLE","NOT_AVAILABLE",None) for v in av))
        fills=[r for r in book["fills"] if (r["qty"]<0)==(side=="SHORT")]
        print("OPEN",side,len(fills),"before_run",sum(datetime.fromisoformat(r["at"])<datetime.fromisoformat("2027-01-01T04:30:46+00:00") for r in fills),
              "sessions",len({r["at"][:10] for r in fills}))
    print("BOOK",len(book["positions"]),len(book["fills"]),sum(p["qty"]<0 for p in book["positions"].values()))
    print("SCENARIO",*(round(scenario(c,a,7,0),4) for c,a in [(30,13),(50,26),(100,52)]))

if __name__=="__main__":
    try:
        audit(sys.argv[1])
    except Exception as e:
        import traceback
        print("BLOCKED",type(e).__name__,traceback.extract_tb(e.__traceback__)[-1].lineno)
        sys.exit(1)
