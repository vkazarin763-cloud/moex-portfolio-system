from __future__ import annotations

from .finam_marketdata import FinamMarketData
from .ledger import Ledger
from .ledger import _dt
from .options import resolve_option_contract
from datetime import date


def sync_finam_prices(ledger: Ledger, client: FinamMarketData | None = None) -> dict:
    """Open paper entries on the first observed post-publication quote and update open trades."""
    client = client or FinamMarketData()
    pending = ledger.pending_virtual_signals()
    result = {"provider": "Finam Trade API", "quotes": 0, "opened_virtual_trades": 0,
              "updated_open_trades": 0, "skipped_prepublication": 0,
              "rejected_pending_instruments": 0, "invalidated_open_trades": 0,
              "closed_by_stop_loss": 0, "closed_by_take_profit": 0,
              "option_chains_checked": 0, "option_contracts_resolved": 0,
              "option_quotes": 0, "opened_option_trades": 0,
              "updated_option_trades": 0, "option_errors": [], "errors": []}
    # Validate old queued symbols against Finam active instruments before requesting quotes.
    if hasattr(client, "resolve_symbol"):
        for item in pending:
            try:
                resolved = client.resolve_symbol(item["instrument"])
                if resolved != item["instrument"]:
                    ledger.normalize_pending_instrument(item["signal_id"], resolved)
            except LookupError as exc:
                if ledger.reject_pending_instrument(item["signal_id"], str(exc)):
                    result["rejected_pending_instruments"] += 1
        pending = ledger.pending_virtual_signals()
    # Validate already-open legacy trades too. Invalid records remain archived but
    # are removed from open tracking and all performance calculations.
    valid_open_instruments = set()
    for instrument in ledger.open_trade_instruments():
        try:
            if hasattr(client, "resolve_symbol"):
                client.resolve_symbol(instrument)
            valid_open_instruments.add(instrument)
        except LookupError as exc:
            result["invalidated_open_trades"] += ledger.invalidate_open_trades_for_instrument(
                instrument, str(exc))
    instruments = valid_open_instruments
    instruments.update(item["instrument"] for item in pending)
    quotes = {}
    for instrument in sorted(instruments):
        try:
            quotes[instrument] = client.latest_quote(instrument)
            result["quotes"] += 1
        except Exception as exc:
            result["errors"].append({"instrument": instrument, "error": str(exc)[:300]})
    for item in pending:
        quote = quotes.get(item["instrument"])
        if not quote:
            continue
        if _dt(quote["observed_at"]) < _dt(item["published_at"]):
            result["skipped_prepublication"] += 1
            continue
        try:
            if ledger.open_virtual_trade(item["signal_id"], quote["observed_at"],
                                         quote["price"], quote["source"]):
                result["opened_virtual_trades"] += 1
        except Exception as exc:
            result["errors"].append({"signal_id": item["signal_id"], "error": str(exc)[:300]})
    for instrument in ledger.open_trade_instruments():
        quote = quotes.get(instrument)
        if not quote:
            continue
        try:
            result["updated_open_trades"] += ledger.mark_to_market(
                instrument, quote["observed_at"], quote["price"], quote["source"])
            exits = ledger.close_trades_on_levels(
                instrument, quote["observed_at"], quote["price"])
            result["closed_by_stop_loss"] += exits["stop_loss"]
            result["closed_by_take_profit"] += exits["take_profit"]
        except Exception as exc:
            result["errors"].append({"instrument": instrument, "error": str(exc)[:300]})

    # Resolve and price options independently from the underlying.
    for idea in ledger.pending_option_ideas():
        try:
            option_symbol = idea.get("option_symbol")
            if not option_symbol:
                expiry = date.fromisoformat(idea["expiration_date"])
                chain = client.options_chain(
                    idea["underlying_symbol"],
                    expiration_date={"year": expiry.year, "month": expiry.month, "day": expiry.day},
                )
                result["option_chains_checked"] += 1
                contract = resolve_option_contract(chain, idea)
                if not contract:
                    continue
                option_symbol = contract["symbol"]
                ledger.resolve_option_idea(idea["signal_id"], option_symbol)
                result["option_contracts_resolved"] += 1
            quote = client.latest_quote(option_symbol)
            result["option_quotes"] += 1
            if _dt(quote["observed_at"]) < _dt(idea["published_at"]):
                continue
            if ledger.open_option_virtual_trade(
                idea["signal_id"], quote["observed_at"], quote["price"], quote["source"]
            ):
                result["opened_option_trades"] += 1
        except Exception as exc:
            result["option_errors"].append({
                "signal_id": idea["signal_id"], "error": str(exc)[:300]
            })

    # Mark option positions using their own premium, never the underlying price.
    open_options = ledger.db.execute(
        "SELECT DISTINCT option_symbol FROM option_virtual_trades WHERE status='open'"
    ).fetchall()
    for (option_symbol,) in open_options:
        try:
            quote = client.latest_quote(option_symbol)
            result["option_quotes"] += 1
            result["updated_option_trades"] += ledger.mark_option_to_market(
                option_symbol, quote["observed_at"], quote["price"]
            )
        except Exception as exc:
            result["option_errors"].append({
                "option_symbol": option_symbol, "error": str(exc)[:300]
            })
    return result
