"""Daily research-only mark-to-market snapshots for persisted hypothetical shorts."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Mapping, Protocol

from portfolio_engine.data.moex_iss import MoexQuote
from portfolio_engine.virtual_short_ledger import ShortFeeModel


@dataclass(frozen=True)
class MarkResult:
    trade_id: str
    instrument: str
    mark_price: Decimal | None
    net_pnl: Decimal | None
    recorded: bool
    exclusion: str | None = None


class MarkStore(Protocol):
    def fetch_open_trades(self) -> list[dict]: ...
    def record_mark(self, *, trade_id: str, instrument: str, observed_at: datetime,
                    mark_price: Decimal, quantity: int, gross_pnl: Decimal,
                    open_fee: Decimal, estimated_close_fee: Decimal,
                    net_pnl: Decimal, source: str) -> bool: ...


def mark_open_virtual_shorts(store: MarkStore, quotes: Mapping[str, MoexQuote], *,
        as_of: datetime, max_quote_age_seconds: int = 300,
        fee_model: ShortFeeModel = ShortFeeModel()) -> tuple[MarkResult, ...]:
    if as_of.tzinfo is None or max_quote_age_seconds <= 0:
        raise ValueError("timezone-aware as_of and positive quote age limit are required")
    results = []
    for row in store.fetch_open_trades():
        instrument = str(row["instrument"])
        trade_id = str(row["trade_id"])
        quote = quotes.get(instrument)
        if quote is None or quote.last is None or quote.observed_at is None:
            results.append(MarkResult(trade_id, instrument, None, None, False, "missing_quote"))
            continue
        age = (as_of - quote.observed_at).total_seconds()
        if age < 0 or age > max_quote_age_seconds:
            results.append(MarkResult(trade_id, instrument, None, None, False, "stale_or_future_quote"))
            continue
        entry = Decimal(str(row["entry_price"]))
        quantity = int(row["quantity"])
        open_fee = Decimal(str(row["open_fee"]))
        gross = (entry - quote.last) * quantity
        close_fee = quote.last * quantity * fee_model.close_buy_rate
        net = gross - open_fee - close_fee
        inserted = store.record_mark(
            trade_id=trade_id, instrument=instrument, observed_at=quote.observed_at,
            mark_price=quote.last, quantity=quantity, gross_pnl=gross,
            open_fee=open_fee, estimated_close_fee=close_fee, net_pnl=net,
            source="MOEX_ISS")
        results.append(MarkResult(trade_id, instrument, quote.last, net, inserted,
                                  None if inserted else "duplicate_mark"))
    return tuple(results)
