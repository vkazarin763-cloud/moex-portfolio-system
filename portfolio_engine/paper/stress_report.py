"""Read-only, deterministic sensitivities for an experimental paper equity book.

No network, broker access, calibrated factor forecasts or execution. All shocks are
explicit assumptions; the source book is never edited. Use signed quantities.
"""
from datetime import datetime, date, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
import argparse
import hashlib
import json

def require_paper(obj):
    if obj.get("research_only") is not True or obj.get("trading_enabled") is not False:
        raise ValueError("paper_only")


def dec(value):
    out = D(str(value))
    if not out.is_finite():
        raise ValueError("nonfinite")
    return out


def aware(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("missing_timezone")
    return stamp


def money(value):
    return str(value.quantize(D(".01")))


def result(delta, base):
    return dict(delta_rub=money(delta), delta_pct=money(delta / base * 100),
                hypothetical_equity_rub=money(base + delta))


def dividend_sensitivity(positions, calendar, observed, days=90):
    # This is expected cash versus cancellation, NOT a portfolio-price shock.
    # No assumption of confirmed entitlement: Finam dates are calendar entries.
    known, unknown, other = [], [], []
    loss, avoided = D(0), D(0)
    try:
        calendar_at = aware(calendar["at"])
        if abs((calendar_at - observed).total_seconds()) > 12 * 3600:
            raise ValueError("calendar_stale")
    except (ValueError, KeyError, TypeError, AttributeError):
        return dict(status="unavailable", unknown_tickers=sorted(positions),
                    known_events=[], known_conditional_delta_rub=None)
    start = observed.astimezone(timezone(timedelta(hours=3))).date()
    end = start + timedelta(days=days)
    for t, (qty, _) in sorted(positions.items()):
        row = calendar.get("rows", {}).get(t, {})
        try:
            checked = aware(row["checked_at"])
            # Calendar timestamp is recorded before requests; allow up to five minutes.
            if row["complete"] is not True or not -300 <= (calendar_at - checked).total_seconds() <= 12 * 3600:
                raise ValueError("calendar_row_stale")
            if abs((checked - observed).total_seconds()) > 12 * 3600:
                raise ValueError("not_aligned")
            events = row["dividends"]
            splits = row["splits"]
            if not isinstance(events, list) or not isinstance(splits, list):
                raise ValueError("missing_calendar")
            candidates = []
            seen_dates = set()
            split_days = [date.fromisoformat(s["date"]) for s in splits]
            for event in events:
                day = date.fromisoformat(event["date"])
                if day < start or day > end:
                    continue
                amount = dec(event["amount"])
                if (day == start or amount < 0 or event["currency"] != "RUB"
                        or day in seen_dates or any(start <= s <= day for s in split_days)):
                    raise ValueError("unsupported_entitlement_or_currency")
                seen_dates.add(day)
                candidates.append((day, amount))
            for day, amount in candidates:
                nominal = qty * amount
                if nominal > 0:
                    loss += nominal
                else:
                    avoided -= nominal
                known.append(dict(ticker=t, date=day.isoformat(), amount_rub=str(amount),
                                  signed_qty=str(qty), cancellation_cash_delta_rub=money(-nominal)))
            if not candidates:
                other.append(t)
        except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError):
            unknown.append(t)
    return dict(status="conditional_calendar_entries_only", horizon_days=days,
                known_events=known, unknown_tickers=unknown, no_in_window_event_tickers=other,
                known_long_receipts_lost_rub=money(loss), known_short_payments_avoided_rub=money(avoided),
                known_conditional_delta_rub=money(avoided-loss),
                complete_calendar=not unknown, entitlement_verified=False,
                limitations=["not_confirmed_entitlement_or_forecast", "no_expected_ex_dividend_price_effect",
                             "tax_and_short_dividend_charge_terms_unverified", "unannounced_dividends_unknown"])


def audit(paper, risk):
    require_paper(paper)
    require_paper(risk)
    observed = aware(paper["observed_at"])
    if aware(risk["source_observed_at"]) != observed:
        raise ValueError("unmatched_risk_snapshot")
    book = paper["book"]
    equity = dec(book["equity"])
    cash = dec(book["cash"])
    base = dec(risk["costs"]["cost_adjusted_equity"])
    costs = [dec(risk["costs"][x]) for x in ("additional_exchange", "additional_broker")]
    if equity <= 0 or base <= 0 or min(costs) < 0 or equity - sum(costs) != base:
        raise ValueError("invalid_equity_or_cost_overlay")
    positions = {}
    for ticker, row in book["positions"].items():
        qty, mark = dec(row["qty"]), dec(row["mark"])
        if qty == 0 or qty != qty.to_integral_value() or mark <= 0:
            raise ValueError("invalid_position")
        positions[ticker] = (qty, mark)
    if cash + sum((q*p for q,p in positions.values()), D(0)) != equity:
        raise ValueError("ledger_not_reconciled")
    long = sum((q*p for q,p in positions.values() if q > 0), D(0))
    short = sum((-q*p for q,p in positions.values() if q < 0), D(0))
    market = []
    for shock in ("-.10", "-.20", ".10"):
        s = D(shock)
        market.append(dict(name="uniform_equity_price_shock", shock_pct=str(s*100),
                           long_delta_rub=money(long*s), short_delta_rub=money(-short*s),
                           **result((long-short)*s, base)))
    market.append(dict(name="adverse_long_short_dislocation", long_price_shock_pct="-20",
                       short_price_shock_pct="20", long_delta_rub=money(-long*D(".20")),
                       short_delta_rub=money(-short*D(".20")), **result(-(long+short)*D(".20"), base)))
    # Higher short borrow rate only; valuation response, financing terms, and
    # future borrowing balances are unknown. Simple ACT/365 fixed gross short.
    extra = short * D(".03") * D(90) / 365
    apr = dec(book["short_apr_assumption"])
    if apr < 0:
        raise ValueError("invalid_short_rate")
    rates = dict(name="hypothetical_short_borrow_rate_increase", apr_increase_pp="3",
                 assumption_apr_pct=str(apr*100), stressed_apr_pct=str((apr+D(".03"))*100),
                 horizon_days=90, **result(-extra, base), valuation_price_effect=None,
                 rate_pass_through_verified=False, limitations=["constant_short_notional", "simple_act_365",
                 "not_a_forecast_of_broker_rate_or_equity_prices"])
    # RUB depreciation: all holdings priced in RUB; no verified issuer currency
    # sensitivity. Offer a purely assumed |price response| <=10% envelope at
    # hypothetical 10% RUB depreciation. It is not a real-world loss bound.
    width = (long+short)*D(".10")
    fx = dict(name="rub_depreciation_sensitivity", rub_depreciation_pct="10",
              assumed_absolute_stock_price_response_cap_pct="10",
              conditional_min=result(-width, base), conditional_max=result(width, base),
              verified_issuer_fx_exposure=False, modeled_point_estimate=None,
              limitations=["symmetric_assumed_response_not_calibrated", "not_a_loss_bound",
                           "issuer_fx_debt_revenues_costs_and_hedges_unknown"])
    dividends = dividend_sensitivity(positions, risk.get("calendar", {}), observed)
    stale = sorted(set(book.get("stale_marks", [])) |
                   {t for t, row in book["positions"].items() if row.get("mark_fresh") is not True})
    complete = book.get("valuation_complete") is True and not stale
    return dict(research_only=True, trading_enabled=False, source_observed_at=paper["observed_at"],
                status="complete_model_marks" if complete else "indicative_stale_marks",
                stale_tickers=stale, baseline_cost_adjusted_equity_rub=money(base), position_count=len(positions),
                gross_long_rub=money(long), gross_short_rub=money(short), market=market,
                rate=rates, fx=fx, dividend_cancellation=dividends,
                limitations=["not_forecast_not_trade_signal", "independent_nonadditive_scenarios",
                             "no_intraday_margin_or_liquidation_simulation", "no_price_slippage_or_exit_fee_change",
                             "paper_equities_only_no_live_account"])


def run(root, output=None):
    names = ("experimental-paper.json", "portfolio-risk-cost.json")
    inputs = {name: (root / name).read_bytes() for name in names}
    report = audit(*(json.loads(inputs[name]) for name in names))
    report["input_sha256"] = {name: hashlib.sha256(raw).hexdigest() for name, raw in inputs.items()}
    path = output or root / "portfolio-stress.json"
    if path.resolve() in {(root / name).resolve() for name in names}:
        raise ValueError("cannot_overwrite_input")
    path.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    print("STRESS", report["status"], report["position_count"], "stale", len(report["stale_tickers"]))
    print("MARKET", [(s["name"], s.get("shock_pct"), s["delta_rub"]) for s in report["market"]])
    print("RATE", report["rate"]["delta_rub"], "FX CONDITIONAL", report["fx"]["conditional_min"]["delta_rub"],
          report["fx"]["conditional_max"]["delta_rub"])
    print("DIVIDEND CONDITIONAL", report["dividend_cancellation"]["known_conditional_delta_rub"])
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    run(args.root, args.output)
