"""Quote-independent fundamental evidence assessment and separate execution gate.

This module deliberately does not manufacture an investment score. It reports
whether point-in-time financial evidence is sufficiently complete for the next
fundamental-analysis stage. Current quotes are consulted only by execution_gate.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Iterable

from portfolio_engine.data.moex_iss import MoexQuote
from portfolio_engine.fundamentals.statements import FinancialStatement


REQUIRED_METRICS = frozenset({
    "revenue", "net_income", "total_assets", "equity",
    "total_debt", "operating_cash_flow",
})


@dataclass(frozen=True)
class FundamentalAssessment:
    instrument: str
    status: str
    statements_considered: int
    available_metrics: tuple[str, ...]
    missing_metrics: tuple[str, ...]
    latest_publication_at: datetime | None
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class ExecutionGateResult:
    instrument: str
    ready: bool
    blocked_reasons: tuple[str, ...]


def assess_fundamentals(
    instrument: str,
    statements: Iterable[FinancialStatement],
    *,
    decision_at: datetime,
) -> FundamentalAssessment:
    """Assess evidence coverage without requiring prices, candles or market hours."""
    if not instrument.strip() or decision_at.tzinfo is None or decision_at.utcoffset() is None:
        raise ValueError("instrument and timezone-aware decision_at are required")
    eligible = tuple(
        item for item in statements
        if item.instrument == instrument and item.eligible_at(decision_at)
    )
    best_statement = max(
        eligible,
        key=lambda item: (
            len(REQUIRED_METRICS.intersection(item.metrics)),
            item.period_end,
            item.published_at,
        ),
        default=None,
    )
    available = frozenset(
        REQUIRED_METRICS.intersection(best_statement.metrics)
    ) if best_statement else frozenset()
    missing = tuple(sorted(REQUIRED_METRICS - available))
    latest = max((item.published_at for item in eligible), default=None)
    reasons: list[str] = []
    if not eligible:
        reasons.append("no_point_in_time_financial_statements")
    if missing:
        reasons.append("missing_required_financial_metrics_in_single_statement")
    status = "ready_for_fundamental_scoring" if best_statement and not missing else "insufficient_fundamental_data"
    return FundamentalAssessment(
        instrument=instrument,
        status=status,
        statements_considered=len(eligible),
        available_metrics=tuple(sorted(available)),
        missing_metrics=missing,
        latest_publication_at=latest,
        reasons=tuple(reasons),
    )


def execution_gate(
    instrument: str,
    *,
    quote: MoexQuote | None,
    decision_at: datetime,
    lot_size: int | None,
    primary_boardid: str | None,
    market_session_open: bool,
    max_quote_age_seconds: int = 180,
    max_spread_pct: Decimal = Decimal("1.5"),
) -> ExecutionGateResult:
    """Fail closed for execution while leaving the fundamental assessment untouched."""
    if decision_at.tzinfo is None or decision_at.utcoffset() is None:
        raise ValueError("decision_at must be timezone-aware")
    if max_quote_age_seconds <= 0 or max_spread_pct < 0:
        raise ValueError("execution quote limits must be positive/non-negative")
    blocked: list[str] = []
    if lot_size is None or lot_size <= 0:
        blocked.append("invalid_or_missing_lot_size")
    if not primary_boardid:
        blocked.append("missing_primary_board")
    if not market_session_open:
        blocked.append("market_session_closed")
    if quote is None:
        blocked.append("quote_missing")
    else:
        if quote.secid != instrument:
            blocked.append("quote_instrument_mismatch")
        if primary_boardid and quote.boardid != primary_boardid:
            blocked.append("quote_board_mismatch")
        if quote.last is None or quote.last <= 0:
            blocked.append("last_price_missing")
        if quote.observed_at is None:
            blocked.append("quote_timestamp_missing")
        elif quote.observed_at.tzinfo is None or quote.observed_at.utcoffset() is None:
            blocked.append("quote_timestamp_not_timezone_aware")
        else:
            age = (decision_at - quote.observed_at).total_seconds()
            if age < 0:
                blocked.append("quote_future_dated")
            elif age > max_quote_age_seconds:
                blocked.append("quote_stale")
        if quote.spread_pct is None:
            blocked.append("spread_missing")
        elif quote.spread_pct > max_spread_pct:
            blocked.append("spread_too_wide")
    return ExecutionGateResult(instrument, not blocked, tuple(blocked))
