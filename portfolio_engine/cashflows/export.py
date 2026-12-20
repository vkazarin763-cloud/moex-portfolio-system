"""Portable audit tables. All amounts are historical research, never order inputs."""
import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path


def export(ledger, directory):
    directory.mkdir(exist_ok=True, parents=True)
    if ledger["trading_enabled"] is not False:
        raise ValueError("Invalid input")
    matched = {}
    with (directory/"metrics.csv").open("w",newline="",encoding="utf-8") as file:
        out = csv.writer(file, lineterminator="\n")
        out.writerow(["issuer","tickers","basis","from","to","metric","value","currency","unit",
                      "original_scale_verified","method","comparison","published_correction_date",
                      "source","sha256","filing_url","correction_id","extracted_at","eligible"])
        for r in ledger["observations"]:
            filing = r["filing"] or {}
            for name,m in sorted(r["metrics"].items()):
                out.writerow([r["issuer_key"]," ".join(r["tickers"]),r["basis"],r["period_start"],
                              r["period_end"],name,m["value"],r["currency"],r["unit"],False,
                              m["method"],m["comparison"],m["published_at"],r["source"],r["sha256"],
                              filing.get("url"),filing.get("correction_id"),r["extracted_at"],False])
    with (directory/"cashflow.csv").open("w",newline="",encoding="utf-8") as file:
        out = csv.writer(file, lineterminator="\n")
        out.writerow(["issuer","tickers","basis","from","to","status","unit","original_scale_verified",
                      "cfo_4100","signed_4221","fcf_proxy","formula","correction_published",
                      "correction_id","source","filing_url","rf_totals_adjustment","eligible"])
        for r in ledger["observations"]:
            facts = r["metrics"]
            filing = r["filing"] or {}
            proxy = facts.get("fcf_proxy",{})
            out.writerow([r["issuer_key"]," ".join(r["tickers"]),r["basis"],r["period_start"],
                          r["period_end"],r["status"],r["unit"]+" "+r["currency"],r["original_okei_verified"],
                          facts.get("operating_cash_flow",{}).get("value"),
                          facts.get("noncurrent_asset_payments",{}).get("value"),
                          proxy.get("value"),proxy.get("method"),filing.get("published_correction_date"),
                          filing.get("correction_id"),r["source"],filing.get("url"),
                          r["flags"]["totals_adjustment"],r["eligible"]])
            if proxy:
                matched.setdefault(r["issuer_key"],[]).append(r)
    with (directory/"changes.csv").open("w",newline="",encoding="utf-8") as file:
        out = csv.writer(file, lineterminator="\n")
        out.writerow(["issuer","tickers","from_end","to_end","unit","change_cfo","change_proxy",
                      "latest_correction_date","method","eligible"])
        for key, group in sorted(matched.items()):
            ordered = sorted(group,key=lambda r:r["period_end"])
            for a,b in zip(ordered,ordered[1:]):
                if (int(b["period_end"][:4])-int(a["period_end"][:4]) != 1
                        or any(a[k]!=b[k] for k in ("basis","currency","unit"))):
                    continue
                def delta(k):
                    return Decimal(b["metrics"][k]["value"])-Decimal(a["metrics"][k]["value"])
                out.writerow([key," ".join(b["tickers"]),a["period_end"],b["period_end"],
                              b["unit"]+" "+b["currency"],delta("operating_cash_flow"),delta("fcf_proxy"),
                              max(r["metrics"]["fcf_proxy"]["published_at"] for r in (a,b)),
                              "later minus earlier; annual RAS; unverified scale",False])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("ledger",type=Path)
    parser.add_argument("directory",type=Path)
    args = parser.parse_args()
    export(json.loads(args.ledger.read_text()), args.directory)
