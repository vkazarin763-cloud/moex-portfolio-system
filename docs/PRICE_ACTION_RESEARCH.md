# Price-action strategy research runner

**Status:** first fixed-rule backtest implementation; research only. No broker connection, orders or live mode. Unit tests cover signal output, gap timeframe gating, chronological splits and basic execution metrics.

## What is tested

The eight preregistered hypotheses in \`config/price_action_strategy_pool.json\` are evaluated independently in LONG and SHORT on actual stored daily/hourly OHLC candles. Gap hypotheses run on daily candles only. No technical indicators are calculated.

## Execution and exits

- A signal is formed using a completed bar only and executed at the next bar open.
- Stop/structure conditions are checked using the prior completed close and executed at the next open. No intrabar stop fill is assumed.
- One position per instrument/strategy; no pyramiding or same-open re-entry after exit.
- Each strategy has a fixed time exit and a structural invalidation rule. Failed-breakout and inside-bar variants also use their predeclared structural return target.
- Entry and exit costs are tested at 5, 10 and 20 basis points per side.
- Each period starts flat. Bars before the period may be used only to calculate a signal; no pre-period position is carried in.

## Chronological periods

- Train: 2022-10-24 through 2024-12-31.
- Validation: 2025.
- Untouched test: 2026 through the latest stored completed date.

The final period is reserved from strategy selection. It is partial, so CAGR is provisional and must not be presented as a completed-year result.

## Outputs

The GitHub Actions workflow restores the public `market-data` release asset with `curl`; it does not require repository secrets or fetch new candles.

- \`reports/price_action_research.json\`
- \`reports/price_action_research_instruments.csv\`
- \`reports/price_action_research_summary.csv\`

Metrics include net return, annualized return, max drawdown, trade count, win rate, profit factor, and instrument breadth. The summary is a median across independently tested instruments, not a pooled portfolio.

## Limitations

The existing data archive is a bounded stock sample, not the full MOEX universe. Futures are not assumed. Calendar mapping is incomplete and is flagged. Borrow availability, short financing, taxes, corporate actions/dividends, market impact and instrument-specific fees are not modeled. Daily gap tests require reliable exchange-session daily opens. Results are hypotheses screening, not evidence of future profitability.
