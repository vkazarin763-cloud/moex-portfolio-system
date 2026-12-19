"""Transparent quality/growth scoring from two adjacent annual statements.

This is not a fair-value estimate or a return probability. It deliberately
contains no current quote, market capitalization, analyst target or price input.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Iterable

from portfolio_engine.fundamentals.research import REQUIRED_METRICS
from portfolio_engine.fundamentals.statements import FinancialStatement

ZERO = Decimal("0")
HUNDRED = Decimal("100")


@dataclass(frozen=True)
class FundamentalQualityScore:
    instrument: str
    status: str
    score: Decimal | None
    growth_score: Decimal | None
    profitability_score: Decimal | None
    stability_score: Decimal | None
    revenue_growth: Decimal | None
    net_margin: Decimal | None
    debt_to_equity: Decimal | None
    operating_cash_conversion: Decimal | None
    period_end: datetime | None
    reasons: tuple[str, ...]


def _linear_score(value: Decimal, points: tuple[tuple[Decimal, Decimal], ...]) -> Decimal:
    if value <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if value <= x1:
            return y0 + (value - x0) * (y1 - y0) / (x1 - x0)
    return points[-1][1]


def score_fundamental_quality(
    instrument: str,
    statements: Iterable[FinancialStatement],
    *,
    decision_at: datetime,
) -> FundamentalQualityScore:
    if not instrument.strip() or decision_at.tzinfo is None or decision_at.utcoffset() is None:
        raise ValueError("instrument and timezone-aware decision_at are required")
    eligible = [
        item for item in statements
        if item.instrument == instrument and item.eligible_at(decision_at)
        and REQUIRED_METRICS.issubset(item.metrics)
    ]
    eligible.sort(key=lambda item: (item.period_end, item.published_at), reverse=True)
    pair = None
    for current in eligible:
        for previous in eligible:
            if current is previous:
                continue
            current_days = (current.period_end - current.period_start).days
            previous_days = (previous.period_end - previous.period_start).days
            if (330 <= current_days <= 370 and 330 <= previous_days <= 370
                    and previous.period_end == current.period_start
                    and previous.statement_type == current.statement_type
                    and previous.currency == current.currency
                    and previous.unit == current.unit):
                pair = (current, previous)
                break
        if pair:
            break
    if pair is None:
        return FundamentalQualityScore(
            instrument, "insufficient_two_adjacent_annual_statements",
            None, None, None, None, None, None, None, None, None,
            ("two_adjacent_complete_statements_with_same_basis_currency_and_unit_required",),
        )

    current, previous = pair
    revenue = current.metrics["revenue"]
    prior_revenue = previous.metrics["revenue"]
    income = current.metrics["net_income"]
    equity = current.metrics["equity"]
    debt = current.metrics["total_debt"]
    operating_cash = current.metrics["operating_cash_flow"]
    if revenue <= ZERO or prior_revenue <= ZERO or equity <= ZERO or debt < ZERO:
        return FundamentalQualityScore(
            instrument, "invalid_financial_denominator", None, None, None, None,
            None, None, None, None, current.period_end,
            ("revenue_equity_must_be_positive_and_debt_non_negative",),
        )

    revenue_growth = (revenue / prior_revenue - Decimal("1")) * HUNDRED
    net_margin = income / revenue * HUNDRED
    debt_to_equity = debt / equity
    cash_conversion = (
        operating_cash / income if income > ZERO else None
    )

    growth_score = _linear_score(revenue_growth, (
        (Decimal("-20"), ZERO), (Decimal("-10"), Decimal("20")),
        (ZERO, Decimal("40")), (Decimal("10"), Decimal("60")),
        (Decimal("20"), Decimal("80")), (Decimal("30"), HUNDRED),
    ))
    profitability_score = _linear_score(net_margin, (
        (Decimal("-10"), ZERO), (ZERO, Decimal("40")),
        (Decimal("5"), Decimal("60")), (Decimal("10"), Decimal("80")),
        (Decimal("20"), HUNDRED),
    ))
    leverage_score = _linear_score(debt_to_equity, (
        (ZERO, HUNDRED), (Decimal("0.25"), HUNDRED),
        (Decimal("0.5"), Decimal("90")), (Decimal("1"), Decimal("75")),
        (Decimal("2"), Decimal("50")), (Decimal("3"), Decimal("25")),
        (Decimal("4"), ZERO),
    ))
    if cash_conversion is None:
        cash_score = Decimal("20") if operating_cash > ZERO else ZERO
    else:
        cash_score = _linear_score(cash_conversion, (
            (ZERO, ZERO), (Decimal("0.4"), Decimal("40")),
            (Decimal("0.7"), Decimal("65")), (Decimal("1"), Decimal("85")),
            (Decimal("1.2"), HUNDRED),
        ))
    stability_score = (leverage_score + cash_score) / Decimal("2")
    total = (
        growth_score * Decimal("0.35")
        + profitability_score * Decimal("0.35")
        + stability_score * Decimal("0.30")
    )
    return FundamentalQualityScore(
        instrument=instrument,
        status="scored",
        score=total.quantize(Decimal("0.01")),
        growth_score=growth_score.quantize(Decimal("0.01")),
        profitability_score=profitability_score.quantize(Decimal("0.01")),
        stability_score=stability_score.quantize(Decimal("0.01")),
        revenue_growth=revenue_growth.quantize(Decimal("0.01")),
        net_margin=net_margin.quantize(Decimal("0.01")),
        debt_to_equity=debt_to_equity.quantize(Decimal("0.0001")),
        operating_cash_conversion=(
            cash_conversion.quantize(Decimal("0.0001")) if cash_conversion is not None else None
        ),
        period_end=current.period_end,
        reasons=("transparent_two_year_financial_quality_score_not_fair_value",),
    )
