# Offline execution-intent preview

This is a Python port of the pure validation portion of the private Finam draft PR.

## What it does
- Validates a qualified MOEX/Finam symbol, stock/future type, LONG/SHORT direction, order type and whole-lot quantity.
- Maps LONG to `buy` and SHORT to `sell`.
- Validates positive prices, limit-order consistency, SL/TP orientation and a 72-hour signal freshness window.
- Returns a `preview_only` dataclass that can be serialized with `to_dict()`.

## Strict safety boundary
- No broker authentication, account access, network calls, database writes or Telegram calls.
- No order submission, amendment, cancellation or stop-order placement.
- Does not verify live quote, actual lot/tick size, trading session, short permission, funds or margin.
- This module is not a trading executor and its output is not authorization to place an order.

Run tests:
```bash
python -m unittest tests.test_execution_intent_preview -v
```
