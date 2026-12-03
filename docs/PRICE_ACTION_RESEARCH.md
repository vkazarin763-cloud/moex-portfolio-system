# Price-action research runner

The runner evaluates the eight preregistered OHLC-only hypotheses in
\`config/price_action_strategy_pool.json\` against the existing persisted daily
MOEX candle archive. It does not access a broker, submit orders, or download
historical candles.

## Execution and risk
Signals are evaluated after a completed daily bar. Entry is at the next daily
open. One position at a time per instrument/strategy/direction; the fixed
holding horizons are declared in the script before results are observed.
The structural stop is the signal-bar low for LONG and high for SHORT. Stop
checks use subsequent daily OHLC; a gap through the stop is filled at the open,
otherwise at the stop. Entry and exit costs are charged separately at 5, 10,
and 20 bps per side. Daily bars cannot establish intraday stop ordering.

## Chronological evaluation
- Train: 2022-10-24 through 2024-12-31
- Validation: 2025
- Untouched test: 2026 through latest stored session (partial year)

The test period must not be used to select variants. CAGR for partial 2026 is
provisional. Results are reported by instrument, strategy, direction, period,
and cost level. Median instrument CAGR is not a portfolio CAGR. Drawdown is
measured from the active-trade mark-to-market return path, including structural
stop fills; inactive instruments are excluded from median drawdown and counted
separately as `active_instruments`.

## Known limitations
The stored universe is a bounded stock sample, not the full MOEX universe.
Historical exchange-calendar mapping is incomplete, so unmapped weekdays retain
source dates and unmapped weekends are excluded. Corporate actions/dividends,
short borrow, financing, taxes, and market impact are not modeled. Intraday
tests are deliberately deferred until hourly session attribution is audited.

A candidate is not considered proven merely because a single instrument or
period exceeds 15%. Independent test profitability, instrument breadth,
year-by-year stability, costs, and drawdown must all be inspected.
