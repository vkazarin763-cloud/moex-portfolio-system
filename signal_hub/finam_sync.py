from __future__ import annotations

from collections import defaultdict

from .finam_marketdata import FinamMarketData
from .ledger import Ledger
from .ledger import _dt


def sync_finam_prices(ledger: Ledger, client: FinamMarketData | None = None) -> dict:
    """Open paper entries on the first observed post-publication quote and update open trades."""
    client = client or FinamMarketData()
    pending = ledger.pending_virtual_signals()
    instruments = set(ledger.open_trade_instruments())
    instruments.update(item["instrument"] for item in pending)
    result = {"provider": "Finam Trade API", "quotes": 0, "opened_virtual_trades": 0,
              "updated_open_trades": 0, "skipped_prepublication": 0, "errors": []}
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
        except Exception as exc:
            result["errors"].append({"instrument": instrument, "error": str(exc)[:300]})
    return result
