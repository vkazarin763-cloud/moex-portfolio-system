"""Deterministic paper journal for hypothetical MOEX equity shorts.

This is not broker execution. Short-sale availability, borrow charges, dividends
in lieu, taxes and market impact are not modeled unless separately supplied.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum
from uuid import uuid4


D = Decimal


class TradeState(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


@dataclass(frozen=True)
class ShortFeeModel:
    open_sell_rate: Decimal = D("0.0028")
    close_buy_rate: Decimal = D("0.0000")

    def __post_init__(self) -> None:
        if not (D("0") <= self.open_sell_rate < D("1")
                and D("0") <= self.close_buy_rate < D("1")):
            raise ValueError("fee rates must be between 0 and 1")


@dataclass(frozen=True)
class ShortTrade:
    trade_id: str
    instrument: str
    opened_at: datetime
    entry_price: Decimal
    quantity: int
    lot_size: int
    open_fee: Decimal
    state: TradeState = TradeState.OPEN
    closed_at: datetime | None = None
    exit_price: Decimal | None = None
    close_fee: Decimal = D("0")
    thesis_id: str = ""
    note: str = ""

    @property
    def gross_pnl(self) -> Decimal | None:
        if self.exit_price is None:
            return None
        return (self.entry_price - self.exit_price) * self.quantity

    @property
    def net_pnl(self) -> Decimal | None:
        if self.gross_pnl is None:
            return None
        return self.gross_pnl - self.open_fee - self.close_fee

    def mark_to_market(self, price: Decimal) -> Decimal:
        if self.state != TradeState.OPEN or price <= 0:
            raise ValueError("mark price must be positive and trade must be open")
        return (self.entry_price - price) * self.quantity - self.open_fee


def open_short(*, instrument: str, opened_at: datetime, entry_price: Decimal,
               lots: int, lot_size: int, fee_model: ShortFeeModel = ShortFeeModel(),
               thesis_id: str = "", note: str = "") -> ShortTrade:
    if not instrument.strip() or opened_at.tzinfo is None:
        raise ValueError("instrument and timezone-aware opened_at are required")
    if entry_price <= 0 or lots <= 0 or lot_size <= 0:
        raise ValueError("entry price, lots and lot size must be positive")
    quantity = lots * lot_size
    notional = entry_price * quantity
    return ShortTrade(
        trade_id=str(uuid4()), instrument=instrument, opened_at=opened_at,
        entry_price=entry_price, quantity=quantity, lot_size=lot_size,
        open_fee=notional * fee_model.open_sell_rate,
        thesis_id=thesis_id, note=note,
    )


def close_short(trade: ShortTrade, *, closed_at: datetime, exit_price: Decimal,
                fee_model: ShortFeeModel = ShortFeeModel()) -> ShortTrade:
    if trade.state != TradeState.OPEN:
        raise ValueError("only open trades can be closed")
    if closed_at.tzinfo is None or closed_at < trade.opened_at or exit_price <= 0:
        raise ValueError("close timestamp/price is invalid")
    close_fee = exit_price * trade.quantity * fee_model.close_buy_rate
    return ShortTrade(
        trade_id=trade.trade_id, instrument=trade.instrument,
        opened_at=trade.opened_at, entry_price=trade.entry_price,
        quantity=trade.quantity, lot_size=trade.lot_size,
        open_fee=trade.open_fee, state=TradeState.CLOSED,
        closed_at=closed_at, exit_price=exit_price, close_fee=close_fee,
        thesis_id=trade.thesis_id, note=trade.note,
    )
