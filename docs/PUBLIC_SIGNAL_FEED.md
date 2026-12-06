# Public signal feed

The fast signal collector writes a sanitized JSON snapshot to
`data/public_signal_feed.json`. A downstream read-only consumer can fetch it
from the public repository's `main` branch:

`https://raw.githubusercontent.com/vkazarin763-cloud/moex-portfolio-system/main/data/public_signal_feed.json`

## Contract

- `schema_version`: integer feed contract version.
- `generated_at`: UTC snapshot time.
- `signal_count`: number of included signals.
- `signals`: recent LONG/SHORT stock and futures signals, at most 72 hours old.

Each signal contains only its stable signal ID, qualified instrument, instrument
type, direction, timestamp, horizon, timeframe, entry/stop prices and target
prices. Raw post text, author, source URL, parsing notes and other source metadata
are deliberately omitted.

Signals without a valid qualified symbol, supported market suffix, valid
timestamp, or explicit LONG/SHORT direction are omitted. Option ideas and
paper-tracking exclusions are omitted. If publication time is absent, collection
time is used and is explicitly represented as the signal timestamp.

This feed is public and informational. It is not a broker order, an execution
instruction, or a guarantee that a signal remains actionable. Consumers must
re-check freshness, symbol mapping, live market data, lot size, tick size,
session, short-sale permission, margin and all execution constraints independently.
