"""Read-only archive stress and isolated synthetic parity with the original book."""
import argparse
import importlib
import json
from datetime import datetime
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from .audit import PINS
from .control import MODEL, Snapshot, plan_snapshot, require


def original(strategy):
    return importlib.import_module(strategy.__package__+".book")


def transition(strategy, raw, previous, inputs):
    """Only synthetic parity. No real short eligibility is inferred."""
    packet = Snapshot.parse(raw)
    data = json.loads(raw)
    require(data["mode"] == "synthetic", "archive_transition_locked")
    plan = plan_snapshot(packet, strategy)
    slots = {k:v["payload"] for k,v in data["slots"].items()}
    state = slots["book"]
    require(D(previous["cash"])*100 == D(state["cash"])+D(state.get("fractional_kop","0")) and
            0 <= D(state.get("fractional_kop","0")) < 1 and
            {k:v["qty"] for k,v in previous["positions"].items()} == state["positions"], "book_mismatch")
    rows = slots["verified"]["rows"]
    now = packet.clock
    require(inputs["rows"] == rows and inputs["costs"] == slots["verified"]["costs"]
            and inputs["dividends"] == slots["verified"]["dividends"], "inputs_mismatch")
    require(set(inputs["costs"]) == {"broker_bps","exchange_bps","slip_bps"}, "cost_basis")
    for k, row in rows.items():
        require(row["events_clear"] is True and strategy.fresh(row["events_at"], now, 86400)
                and row.get("multiplier") == 1, "corporate_or_multiplier")
        old = state["positions"].get(k,0)
        if old < 0 or plan["targets"].get(k,{}).get("direction") == "SHORT":
            terms = row.get("loan",{})
            require(terms.get("symbol") == k and terms.get("verified") is True
                    and terms.get("day_count") == "ACT/365" and terms.get("dividends_complete") is True
                    and terms.get("margin_verified") is True and 0 < D(str(terms["margin_ratio"])) < D("Infinity")
                    and row.get("shortable") is True and row["borrow_qty"] >= max(1,-old)
                    and strategy.fresh(row["borrow_at"],now,900)
                    and 0 <= D(str(row["borrow_apr"])) <= 1, "loan_locked")
            start = datetime.fromisoformat(terms["from"])
            end = datetime.fromisoformat(terms["until"])
            require(start <= now < end and (old >= 0 or start <= datetime.fromisoformat(previous["last"])),
                    "loan_duration")
    for event in inputs["dividends"]:
        require(event["ticker"] in rows and event["verified"] is True, "dividend_gap")
    new, decisions = original(strategy).cycle(previous,slots["market"],inputs,slots["news"],now,True)
    require(D(new["cash"]) >= 0, "cash_gap")
    reserved = sum(-p["qty"]*D(str(slots["market"]["quotes"][k]["ask"]))*
                   (1+D(str(rows[k]["loan"]["margin_ratio"])))
                   for k,p in new["positions"].items() if p["qty"] < 0)
    require(D(new["cash"]) >= reserved, "margin_gap")
    return new, decisions


def archive(path):
    require(sha256(path.read_bytes()).hexdigest() == PINS["17883740438.zip"], "archive_pin")
    with ZipFile(path) as z:
        q, s, structure = [json.loads(z.read(k+".json")) for k in
                           ("quote-synchronization","portfolio-stress","portfolio-structure")]
    require(q["source_observed_at"] == s["source_observed_at"] == structure["source_observed_at"], "clock")
    current = structure["structures"]["current"]
    rows = q["rows"]
    strict = [r for r in rows if r["strict_quote_at_cycle"] is True]
    def exposure(group):
        long = sum(D(r["gross_model_mark_rub"]) for r in group if r["qty"] > 0)
        short = sum(D(r["gross_model_mark_rub"]) for r in group if r["qty"] < 0)
        return dict(count=len(group),long=long,short=short,gross=long+short,net=long-short)
    full = exposure(rows)
    require(all(abs(full[k]-D(current[k+"_rub"])) <= D(".01") for k in ("long","short","gross","net")), "totals")
    return dict(as_of=q["source_observed_at"],currency="RUB",mode="historical_indicative",
                stale=len(s["stale_tickers"]),all_marks=full,strict_subset=exposure(strict),
                top3_pct_of_gross=current["issuer"]["top3_weight_pct"],verified_sector=None,
                market_stress=[(r["name"],r.get("shock_pct"),r["delta_rub"]) for r in s["market"]],
                exact_control=MODEL,parity="blocked",short="locked",execution=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive",type=Path)
    print(json.dumps(archive(parser.parse_args().archive),default=str))
