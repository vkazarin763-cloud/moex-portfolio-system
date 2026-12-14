# Robert Carver / MOEX: isolated research

Status: research design only. No production integration, no scheduled execution, no Telegram delivery, and no broker access.

## Research objective

Evaluate whether systematic futures methods documented by Robert Carver can be adapted to a small, liquid MOEX futures universe. The work is experimental. It must not be presented as a profitable strategy before out-of-sample and shadow results support that conclusion.

## Author and source verification

- Robert Carver's professional background is documented by Queen Mary University of London and the publisher: derivatives trading at Barclays, portfolio management at AHL, and responsibility for a multi-billion-dollar fixed-income portfolio.
- Carver states on his own biography page that he trades and invests his own money using methods described in his books.
- Primary futures strategy source: *Advanced Futures Trading Strategies* (2023), which describes 30 futures strategies, their rules, historical behaviour, and risk.
- Supporting system-design source: *Systematic Trading* (2015), for system construction, forecast scaling, position sizing, and portfolio risk.
- Public implementation reference: https://github.com/pst-group/pysystemtrade

## Licensing boundary

The public `pysystemtrade` repository declares GNU GPL-3.0 (not Apache-2.0). Do not copy, vendor, or adapt its source files into this repository unless the project owner explicitly chooses to accept the applicable GPL obligations after reviewing them. This research will use independently written code based on published concepts and documented rules, with attribution; it will not reproduce book text or proprietary material. Recheck the upstream license before any code reuse.

## Separation requirements

- Keep this research under its own package, report, and virtual ledger.
- Do not modify existing scanners, signal scoring, existing virtual-trade ledgers, Telegram routes, secrets, or Cron-job.org configuration.
- No live orders, no broker account access, no automatic execution.
- No new scheduled workflow until a validated research runner and data policy exist.
- Any eventual runner must be manually invoked or explicitly approved as a separate shadow process.

## Candidate methodology

The futures book covers multiple distinct families, including trend following, carry, breakouts, fast mean reversion, cross-instrument spreads, and calendar strategies. Do not treat all 30 strategies as one system. Select a small number for independent evaluation and record the exact rule version and source for each.

Use *Systematic Trading* as the supporting framework for:
1. Trend / carry forecast construction and scaling, where applicable to the selected strategy.
2. Volatility estimation and risk-based position sizing.
3. Portfolio-level diversification and exposure constraints.
4. Turnover, commissions, spread, slippage, and roll costs.
5. Robustness across parameters and market regimes.

Do not mix Carver methods with the previously discussed Clenow breakout model. Clenow and Carver are separate research tracks and must have separate names, ledgers, and results.

## MOEX data and contract controls

- Start with a small universe selected from current MOEX futures metadata using observed liquidity, turnover, and open interest; never hardcode a guessed list as "most liquid".
- Resolve each exact contract series from exchange/provider metadata.
- Persist contract multiplier / point value, tick size, price step, expiry, settlement details, and currency. Missing or contradictory contract metadata means the contract is excluded.
- Model expiries and rolls explicitly. Never stitch raw contract prices without a documented adjustment method.
- Keep raw contract candles separate from any derived continuous series.
- Validate candle timestamps, duplicates, gaps, zero-volume bars, stale data, and session boundaries.
- Record data provider, retrieval time, source timestamp, and coverage for every dataset.

## Data availability gate

The current repository's Finam adapter documents a maximum of 365 days for daily bars and 30 days for hourly bars. That is sufficient only for a preliminary implementation check, not a convincing long-horizon validation.

MOEX ISS exposes futures candles and candle-availability borders. Historical ISS access can be permission/subscription-dependent. Before a performance backtest, query the exact eligible contracts and intervals, record actual available date ranges, and confirm whether the required history is accessible without a paid subscription. Do not silently substitute synthetic or incomplete history.

If only one year is available, label results "preliminary", do not claim long-term edge, and continue a separate forward shadow test while accumulating observations.

## Validation protocol

1. Verify source rules and translate them into a written, versioned specification.
2. Build deterministic unit tests with hand-calculated examples.
3. Validate contract metadata and candle coverage before strategy calculations.
4. Use chronological in-sample / validation / untouched out-of-sample periods; no random shuffling.
5. Include realistic fees, bid/ask spread, slippage, contract multipliers, roll effects, and rejected/missing data.
6. Report net return, annualized volatility, maximum drawdown, Sharpe/Sortino where meaningful, turnover, exposure, trade count, and per-contract contribution.
7. Run parameter sensitivity and regime splits; disclose weak periods and concentration.
8. Only after the historical gates pass, start an isolated virtual ledger. No real-money trading.

## Initial acceptance criteria

- No changes to existing production paths.
- No trade can be opened from future, stale, or missing data.
- Every simulated P/L uses verified contract point value and costs.
- Every roll is explicit and auditable.
- Reports distinguish gross and net results and identify data limitations.
- A strategy is not promoted based on a single favorable period or a small number of trades.
