"""Read-only, cost-adjusted portfolio and paired index diagnostics.

No index estimates, broker queries, fills or new prices. Uses only one linked
readiness artifact and an optional previous diagnostic from the same ledger.
"""
from datetime import datetime
from decimal import Decimal as D, InvalidOperation
from pathlib import Path
import argparse
import hashlib
import json
import math

TOLERANCE = D("0.0001")
MAX_OFFSET = 120
INDEXES = {
    "IMOEX": {"type": "price_index", "source": "https://www.moex.com/ru/index/IMOEX",
              "limitation": "excludes_dividends_not_equity_total_return"},
    "RGBITR": {"type": "government_bond_total_return_index", "source": "https://www.moex.com/ru/index/RGBITR",
               "limitation": "duration_above_one_year_market_price_and_coupon_return_not_deposit_or_guaranteed_ofz_yield"},
}
COST_POLICY = ("booked_broker_exchange_borrow_plus_unbooked_broker_exchange_estimates"
               "_no_exit_fees_for_ongoing_nav_v1")


def dec(value):
    """Do not silently treat missing or unparseable fields as zero."""
    if isinstance(value, bool):
        raise ValueError("boolean_numeric")
    try:
        v = D(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("invalid_numeric") from exc
    if not v.is_finite():
        raise ValueError("nonfinite_numeric")
    return v


def timestamp(value):
    t = datetime.fromisoformat(value)
    if t.utcoffset() is None:
        raise ValueError("naive_timestamp")
    return t


def require_paper(*objects):
    for obj in objects:
        if obj.get("research_only") is not True or obj.get("trading_enabled") is not False:
            raise ValueError("paper_only")


def close(a, b, name):
    if abs(a - b) > TOLERANCE:
        raise ValueError(name)


def pct(value, initial):
    return str(value / initial * 100)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def reconciliation(paper, journal, quality, risk):
    require_paper(paper, journal, quality, risk)
    b = paper["book"]
    observed = timestamp(paper["observed_at"])
    if any(timestamp(x) != observed for x in
           (b["last"], risk["source_observed_at"], quality["source_observed_at"])):
        raise ValueError("mixed_snapshot")
    equity, initial, cash = map(dec, (b["equity"], b["initial"], b["cash"]))
    if min(equity, initial) <= 0:
        raise ValueError("nonpositive_equity")
    close(dec(quality["model_equity"]), equity, "quality_equity_mismatch")
    p = b["positions"]
    jr = journal["open_positions"]
    j = {x["ticker"]: x for x in jr}
    if len(j) != len(jr) or set(j) != set(p):
        raise ValueError("journal_position_identity")
    marked_value = unrealized = D(0)
    for ticker, row in p.items():
        qty, mark, entry = map(dec, (row["qty"], row["mark"], row["avg"]))
        if qty == 0 or int(qty) != qty or min(mark, entry) <= 0:
            raise ValueError("invalid_position")
        x = j[ticker]
        if (x["direction"] != ("LONG" if qty > 0 else "SHORT") or dec(x["qty"]) != abs(qty)
                or dec(x["mark"]) != mark or dec(x["entry_price"]) != entry):
            raise ValueError("journal_position_value")
        mark_pnl = qty * (mark-entry)
        close(dec(x["unrealized_pnl"]), mark_pnl, "journal_marked_pnl")
        marked_value += qty*mark
        unrealized += mark_pnl
    close(cash+marked_value, equity, "cash_plus_marks")
    close(dec(b["unrealized"]), unrealized, "book_unrealized")
    c = risk["costs"]
    broker, exchange, borrow = map(dec, (b["broker"], b["exchange"], b["borrow"]))
    booked = broker+exchange+borrow
    dividends = sum(map(dec, b["dividends"].values()), D(0))
    gross_closed = dec(b["gross_realized"])
    net_model = gross_closed - booked + dividends
    close(dec(b["net_realized"]), net_model, "book_realized_definition")
    close(equity-initial, net_model+unrealized, "book_total_pnl")
    for key, actual in (("booked_broker", broker), ("booked_exchange", exchange), ("booked_borrow", borrow)):
        close(dec(c[key]), actual, "cost_snapshot_mismatch")
    additional = dec(c["additional_exchange"])+dec(c["additional_broker"])
    exit_fee = dec(c["estimated_exit_broker"])+dec(c["estimated_exit_exchange"])
    if min(broker, exchange, borrow, dec(c["additional_exchange"]), dec(c["additional_broker"]),
           dec(c["estimated_exit_broker"]), dec(c["estimated_exit_exchange"])) < 0:
        raise ValueError("negative_cost")
    adjusted, liquidation = equity-additional, equity-additional-exit_fee
    if min(adjusted, liquidation) <= 0:
        raise ValueError("nonpositive_adjusted_equity")
    for key, actual in (("cost_adjusted_equity", adjusted), ("cost_adjusted_pnl", adjusted-initial),
                        ("liquidation_equity_estimate", liquidation), ("liquidation_pnl_estimate", liquidation-initial)):
        close(dec(c[key]), actual, "cost_reconciliation")
    closed_rows = journal["closed_trades"]
    closed_net = sum((dec(x["net_pnl"]) for x in closed_rows), D(0))
    close(closed_net, dec(journal["closed_net_pnl"]), "closed_pnl_journal")
    open_net = sum((dec(x["net_pnl"]) for x in jr), D(0))
    # Journal may omit corporate actions or certain costs: expose residual,
    # never silently attribute it to closed trades or zero it.
    journal_residual = equity-initial-closed_net-open_net
    if not closed_rows:
        close(gross_closed, D(0), "gross_closed_without_trades")
    stale = list(b["stale_marks"])
    if len(stale) != len(set(stale)) or not set(stale) <= set(p):
        raise ValueError("stale_identity")
    marks_complete = b.get("valuation_complete") is True and not stale
    if b.get("valuation_complete") is True and stale:
        raise ValueError("false_complete_marks")
    # All source marks must be synchronous with portfolio observation.
    fresh_marks = []
    for ticker, row in p.items():
        try:
            age = (observed-timestamp(row["mark_at"])).total_seconds()
            if row.get("mark_fresh") is True and 0 <= age <= MAX_OFFSET:
                fresh_marks.append(ticker)
        except (KeyError, TypeError, ValueError):
            pass
    synchronous_marks = marks_complete and len(fresh_marks) == len(p)
    # Rate methodology changes can restate previous cost estimates. Reset the
    # comparison anchor rather than attribute a method change to performance.
    tariff = {k:c[k] for k in ("tariff","buy_broker_pct","sell_broker_pct",
                               "securities_margin_public_apr_pct","exchange_taker_pct_each_side")}
    for k in ("buy_broker_pct","sell_broker_pct","securities_margin_public_apr_pct",
              "exchange_taker_pct_each_side"):
        tariff[k] = str(dec(tariff[k]).normalize())
        if dec(tariff[k]) < 0:
            raise ValueError("negative_tariff_rate")
    model = {
        "initial_capital_rub": str(initial),
        "model_equity_rub": str(equity),
        "model_pnl_rub": str(equity-initial),
        "gross_closed_pnl_rub": str(gross_closed),
        "closed_count": len(closed_rows),
        "closed_net_journal_rub": str(closed_net),
        "open_count": len(p),
        "open_gross_marked_pnl_rub": str(unrealized),
        "open_net_journal_rub": str(open_net),
        "journal_residual_rub": str(journal_residual),
        "booked_costs_all_positions_rub": str(booked),
        "book_net_realized_includes_open_costs_rub": str(net_model),
        "booked_dividends_rub": str(dividends),
        "additional_costs_estimate_rub": str(additional),
        "cost_adjusted_equity_rub": str(adjusted),
        "cost_adjusted_pnl_rub": str(adjusted-initial),
        "cost_adjusted_return_since_model_initial_pct": pct(adjusted-initial, initial),
        "exit_costs_estimate_rub": str(exit_fee),
        "liquidation_equity_estimate_rub": str(liquidation),
        "liquidation_pnl_estimate_rub": str(liquidation-initial),
        "liquidation_return_since_model_initial_pct": pct(liquidation-initial, initial),
        "stale_tickers": sorted(stale),
        "mark_count_synchronous": len(fresh_marks),
        "mark_count_total": len(p),
        "complete_synchronous_marks": synchronous_marks,
        "cost_policy": COST_POLICY,
        "tariff_assumptions": tariff,
        "profit_is_realized": False,
        "limitations": c["limitations"],
    }
    return observed, b, adjusted, model


def valid_index(row, observed, ledger):
    """Validate existing official-source quality observation; no synthetic quote."""
    if row.get("status") != "indicative":
        return None, "index_unavailable"
    try:
        base = row["baseline"]
        if not ledger or base["ledger"] != ledger:
            return None, "index_ledger_mismatch"
        at, idx_at = timestamp(row["at"]), timestamp(row["index_at"])
        base_at, base_idx_at = timestamp(base["at"]), timestamp(base["index_at"])
        if at != observed or base_at > observed or base_idx_at > idx_at:
            return None, "index_time_mismatch"
        offset = abs((observed-idx_at).total_seconds())
        base_offset = abs((base_at-base_idx_at).total_seconds())
        stated_offset, stated_base = float(row["offset_seconds"]), float(base["offset_seconds"])
        if (not math.isfinite(stated_offset) or not math.isfinite(stated_base)
                or abs(offset-stated_offset) > .01 or abs(base_offset-stated_base) > .01):
            return None, "offset_mismatch"
        # The quality report's old reference is used ONLY to normalise index
        # levels. Its historical portfolio NAV and mark coverage do not enter
        # the return formula. The reference factor cancels when we divide two
        # index observations sharing the same reference hash. Require alignment
        # at the NEW anchor/current observation, independently of old marks.
        if offset > MAX_OFFSET:
            return None, "index_time_unaligned"
        factor = 1+dec(row["index_return_pct"])/100
        if factor <= 0 or dec(base["price"]) <= 0:
            return None, "invalid_index_return"
        return {"source_baseline_sha256": digest(base), "factor": str(factor),
                "index_at": idx_at.isoformat(), "offset_seconds": offset}, None
    except (KeyError, ValueError, TypeError, ArithmeticError):
        return None, "invalid_index_observation"


def compare(paper, journal, quality, risk, previous=None, source_run=None):
    observed, b, adjusted, model = reconciliation(paper, journal, quality, risk)
    ledger = str(b["fills"][0]["id"]) if b.get("fills") else None
    indexes = {}
    blockers = []
    current = {}
    for ticker, meta in INDEXES.items():
        point, problem = valid_index(quality.get("benchmarks", {}).get(ticker, {}), observed, ledger)
        indexes[ticker] = {**meta, "status": "blocked" if problem else "observed",
                           "reason": problem, "portfolio_return_pct": None,
                           "index_return_pct": None, "excess_pct_points": None}
        if point is None:
            blockers.append(ticker+":"+problem)
        else:
            current[ticker] = point
            indexes[ticker]["index_at"] = point["index_at"]
            indexes[ticker]["offset_seconds"] = point["offset_seconds"]
    if not ledger:
        blockers.append("portfolio_not_started")
    if not model["complete_synchronous_marks"]:
        blockers.append("portfolio_marks_incomplete_or_unsynchronised")
    if abs(dec(model["journal_residual_rub"])) > TOLERANCE:
        blockers.append("unexplained_journal_difference")
    anchor = None
    history_note = None
    if previous:
        require_paper(previous)
        if previous.get("schema_version") != 1 or previous.get("cost_policy") != COST_POLICY:
            history_note = "prior_schema_or_cost_policy_changed"
        elif previous.get("model", {}).get("tariff_assumptions") != model["tariff_assumptions"]:
            history_note = "tariff_method_changed_common_anchor_reset"
        elif previous.get("ledger") != ledger:
            history_note = "ledger_changed"
        elif timestamp(previous["source_observed_at"]) > observed:
            raise ValueError("out_of_order_performance_snapshot")
        else:
            anchor = previous.get("anchor")
            if anchor:
                if timestamp(anchor["at"]) > observed or dec(anchor["cost_adjusted_equity_rub"]) <= 0:
                    raise ValueError("invalid_anchor")
                if set(anchor["indexes"]) != set(INDEXES):
                    raise ValueError("invalid_anchor_indexes")
                if any(dec(x["factor"]) <= 0 for x in anchor["indexes"].values()):
                    raise ValueError("invalid_anchor_factor")
    status = "blocked"
    elapsed = None
    if not blockers:
        if anchor and any(anchor["indexes"][t]["source_baseline_sha256"] != current[t]["source_baseline_sha256"]
                          for t in INDEXES):
            anchor = None
            history_note = "quality_index_reference_changed_common_anchor_reset"
        if anchor is None:
            anchor = dict(at=observed.isoformat(), cost_adjusted_equity_rub=str(adjusted), indexes=current)
            status = "baseline_established_no_return_yet"
        else:
            elapsed = (observed-timestamp(anchor["at"])).total_seconds()
            if elapsed == 0:
                status = "baseline_established_no_return_yet"
            elif any(timestamp(current[t]["index_at"]) <= timestamp(anchor["indexes"][t]["index_at"]) for t in INDEXES):
                blockers.append("index_observation_not_advanced")
            else:
                status = "comparable_price_and_ofz_index_observation"
                port_pct = (adjusted/dec(anchor["cost_adjusted_equity_rub"])-1)*100
                for t in INDEXES:
                    index_pct = (dec(current[t]["factor"])/dec(anchor["indexes"][t]["factor"])-1)*100
                    indexes[t].update(status="comparable", portfolio_return_pct=str(port_pct),
                                      index_return_pct=str(index_pct), excess_pct_points=str(port_pct-index_pct))
    return dict(schema_version=1, research_only=True, trading_enabled=False, ledger=ledger,
                source_observed_at=observed.isoformat(), source_run=source_run,
                input_sha256={k:digest(x) for k,x in (("paper",paper),("journal",journal),("quality",quality),("risk",risk))},
                cost_policy=COST_POLICY, model=model, comparison_status=status, comparison_blockers=blockers,
                anchor=anchor, history_note=history_note, elapsed_seconds=elapsed, benchmarks=indexes,
                limitations=["same_observation_and_common_baseline_required",
                             "old_quality_reference_is_only_index_denominator_not_portfolio_anchor",
                             "no_annualization_or_extrapolation_from_short_history",
                             "not_since_model_inception_unless_anchor_matches_inception",
                             "portfolio_dividends_splits_tax_actual_margin_and_extra_slippage_not_complete",
                             "index_values_exclude_investable_product_commissions_and_taxes",
                             "stock_total_return_comparison_unavailable_in_linked_readiness_MCFTR_not_fetched",
                             "no_live_orders_no_trade_recommendations"])


def run(root, output, previous=None, source_run=None):
    def load(name):
        return json.loads((root/name).read_text())
    old = json.loads(previous.read_text()) if previous and previous.is_file() else None
    result = compare(load("experimental-paper.json"), load("experimental-trade-journal.json"),
                     load("portfolio-quality.json"), load("portfolio-risk-cost.json"), old, source_run)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    m = result["model"]
    print("PAPER PERFORMANCE", m["closed_count"], m["closed_net_journal_rub"],
          m["cost_adjusted_pnl_rub"], m["liquidation_pnl_estimate_rub"],
          m["mark_count_synchronous"], m["mark_count_total"], result["comparison_status"])
    print("COMPARISON BLOCKERS", result["comparison_blockers"])
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--previous", type=Path)
    p.add_argument("--source-run")
    a = p.parse_args()
    run(a.root, a.output, a.previous, a.source_run)
