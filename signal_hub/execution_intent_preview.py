from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

Direction = Literal["LONG", "SHORT"]
OrderType = Literal["market", "limit"]
InstrumentType = Literal["stock", "future"]
TimeInForce = Literal["day", "good_till_cancelled"]

_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,39}@[A-Z0-9_-]{2,12}$")


@dataclass(frozen=True)
class ExecutionIntentPreview:
    """Validated, offline-only representation; it cannot be submitted to a broker."""

    source_signal_id: str
    instrument: str
    instrument_type: InstrumentType
    direction: Direction
    side: Literal["buy", "sell"]
    order_type: OrderType
    quantity_lots: int
    signal_price: str | None
    limit_price: str | None
    stop_loss: str | None
    take_profit: str | None
    time_in_force: TimeInForce
    signal_created_at: str
    status: Literal["preview_only"] = "preview_only"
    broker_submission_implemented: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _price(value: Any, field: str) -> str | None:
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field} must be a positive decimal") from None
    if not number.is_finite() or number <= 0:
        raise ValueError(f"{field} must be a positive decimal")
    return format(number, "f")


def prepare_execution_intent_preview(signal: dict[str, Any], *, now: datetime | None = None) -> ExecutionIntentPreview:
    """Validate a signal and prepare a preview object; performs no I/O or trading."""
    if not isinstance(signal, dict):
        raise ValueError("signal must be an object")

    source_id = str(signal.get("source_signal_id") or signal.get("signal_id") or "").strip()
    if not source_id or len(source_id) > 128:
        raise ValueError("source_signal_id is required and must be at most 128 characters")

    instrument = str(signal.get("instrument") or "").strip().upper()
    if not _SYMBOL.fullmatch(instrument):
        raise ValueError("instrument must be a qualified exchange symbol")

    instrument_type = str(signal.get("instrument_type") or "").lower()
    if instrument_type not in {"stock", "future"}:
        raise ValueError("instrument_type must be stock or future")

    direction = str(signal.get("direction") or "").upper()
    if direction not in {"LONG", "SHORT"}:
        raise ValueError("direction must be LONG or SHORT")

    order_type = str(signal.get("order_type") or "").lower()
    if order_type not in {"market", "limit"}:
        raise ValueError("order_type must be market or limit")

    quantity = signal.get("quantity_lots", signal.get("quantity"))
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("quantity_lots must be a positive whole number")

    time_in_force = str(signal.get("time_in_force") or "day").lower()
    if time_in_force not in {"day", "good_till_cancelled"}:
        raise ValueError("unsupported time_in_force")

    created_raw = str(signal.get("signal_created_at") or signal.get("published_at") or "")
    try:
        created = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("signal_created_at must be an ISO-8601 UTC timestamp") from None
    if created.tzinfo is None or created.utcoffset() != timedelta(0) or not created_raw.endswith("Z"):
        raise ValueError("signal_created_at must be an ISO-8601 UTC timestamp ending in Z")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    current = current.astimezone(timezone.utc)
    if created > current + timedelta(minutes=5) or created < current - timedelta(hours=72):
        raise ValueError("signal_created_at is outside the accepted freshness window")

    signal_price = _price(signal.get("signal_price", signal.get("entry_price")), "signal_price")
    limit_price = _price(signal.get("limit_price"), "limit_price")
    stop_loss = _price(signal.get("stop_loss", signal.get("stop_price")), "stop_loss")
    take_profit = _price(signal.get("take_profit"), "take_profit")

    if order_type == "limit" and limit_price is None:
        raise ValueError("limit_price is required for a limit order")
    if order_type == "market" and limit_price is not None:
        raise ValueError("limit_price must be omitted for a market order")

    reference = Decimal(limit_price or signal_price) if (limit_price or signal_price) else None
    if reference is not None:
        if stop_loss is not None:
            stop = Decimal(stop_loss)
            if (direction == "LONG" and stop >= reference) or (direction == "SHORT" and stop <= reference):
                raise ValueError("stop_loss is on the wrong side of the reference price")
        if take_profit is not None:
            target = Decimal(take_profit)
            if (direction == "LONG" and target <= reference) or (direction == "SHORT" and target >= reference):
                raise ValueError("take_profit is on the wrong side of the reference price")

    return ExecutionIntentPreview(
        source_signal_id=source_id,
        instrument=instrument,
        instrument_type=instrument_type,  # type: ignore[arg-type]
        direction=direction,  # type: ignore[arg-type]
        side="buy" if direction == "LONG" else "sell",
        order_type=order_type,  # type: ignore[arg-type]
        quantity_lots=quantity,
        signal_price=signal_price,
        limit_price=limit_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        time_in_force=time_in_force,  # type: ignore[arg-type]
        signal_created_at=created.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
    )
