"""Fail-closed pre-trade checks. This module does not submit orders."""
from dataclasses import dataclass
from decimal import Decimal
from datetime import datetime, timezone


@dataclass(frozen=True)
class ExecutionConfig:
    live_enabled: bool = False
    equity_only: bool = True
    minimum_lot_only: bool = True
    max_order_notional: Decimal = Decimal("10000")


@dataclass(frozen=True)
class OrderIntent:
    instrument: str
    side: str
    quantity: int
    lot_size: int
    notional: Decimal
    quote_at: datetime
    is_equity: bool
    permissions_verified: bool
    cash_verified: bool
    market_open: bool


def validate_intent(intent: OrderIntent, config: ExecutionConfig, now: datetime,
                    max_quote_age_seconds: int = 60) -> tuple[str, ...]:
    reasons = []
    if not config.live_enabled:
        reasons.append("live_trading_disabled")
    if not intent.instrument.strip():
        reasons.append("missing_instrument")
    if intent.side not in {"BUY", "SELL"}:
        reasons.append("invalid_side")
    if intent.quantity <= 0 or intent.lot_size <= 0 or intent.quantity % intent.lot_size:
        reasons.append("invalid_lot_quantity")
    if config.minimum_lot_only and intent.quantity != intent.lot_size:
        reasons.append("not_minimum_lot")
    if config.equity_only and not intent.is_equity:
        reasons.append("non_equity_instrument")
    if not intent.permissions_verified:
        reasons.append("permissions_unverified")
    if not intent.cash_verified:
        reasons.append("cash_or_margin_unverified")
    if not intent.market_open:
        reasons.append("market_closed")
    if intent.quote_at.tzinfo is None or now.tzinfo is None:
        reasons.append("timezone_missing")
    elif (now - intent.quote_at).total_seconds() < 0 or (now - intent.quote_at).total_seconds() > max_quote_age_seconds:
        reasons.append("stale_or_future_quote")
    if intent.notional <= 0 or intent.notional > config.max_order_notional:
        reasons.append("order_notional_limit")
    return tuple(reasons)


def deterministic_intent_id(account_id: str, rebalance_id: str, instrument: str,
                            side: str, quantity: int) -> str:
    """Stable key for deduplication; broker idempotency still requires verified API support."""
    import hashlib
    raw = "|".join((account_id, rebalance_id, instrument, side, str(quantity)))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
