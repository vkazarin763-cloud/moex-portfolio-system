# Daily strategy family discovery — experiment branch

**Status:** first fixed-parameter portfolio-level discovery pass. Research only; no paper or live execution.

## Objective

Stop tuning the SMA130/325 hourly SHORT experiment. Evaluate several structurally different daily strategies as equal-weight long-only portfolios and require them to clear a cash/deposit hurdle, not merely produce a positive backtest.

## Candidate families

- Cross-sectional momentum: top 10 instruments by positive 60-session return.
- Medium-term momentum: top 10 by positive 120-session return.
- Mean reversion: 10 instruments with the weakest 20-session return.
- Donchian breakout: instruments closing above the prior 55-session high, ranked by 55-session return.
- Trend filter: close and SMA50 above SMA200, ranked by positive 50-session return.
- Equal-weight buy-and-hold is a market exposure control, not a strategy candidate.

All rules are fixed in advance. No parameter grid or automatic winner selection is permitted in this first pass.

## Execution and cost assumptions

- Signals use only completed daily closes and are executed at the next common-session open.
- Long-only equal-weight portfolio, maximum 10 holdings.
- Rebalance every five common trading sessions.
- Charge 10 bps per 100% one-way portfolio turnover, including initial entry and final liquidation.
- Use only the intersection of valid dates across eligible stored histories. Never forward-fill missing prices.
- Each reported calendar-year period starts flat; signal warm-up uses prior available data.

## Deposit hurdle

The first pass reports constant annual compounding sensitivity scenarios of 10%, 15%, and 20%. These are explicit hurdle scenarios, **not actual historical bank deposit offers**. They prevent a positive but weak trading return from being called successful. Before any strategy is considered a candidate, replace or supplement these scenarios with a dated historical deposit-rate series from the Bank of Russia and the user's actual available deposit terms.

## Required interpretation

Compare full-period CAGR and total return with the deposit scenarios, and inspect every calendar-year result, maximum drawdown, and Sharpe. A strategy that beats a hurdle only in one short regime or only before costs fails. The output is a research screen, not proof of future profitability.

## Known limitations

- Current bounded instrument sample may have survivorship bias and is not the complete MOEX universe.
- Corporate actions and dividends are not independently adjusted or verified.
- Constant deposit-rate scenarios are not a substitute for actual historical bank offers or taxes.
- Borrow, financing, taxes, and market impact are not modeled; candidates are long-only in this pass.
- Official calendar coverage remains incomplete; the report must retain the provisional session-mapping warning.
- Equal-weight portfolio results are hypothetical and not a recommendation to invest.

## Data efficiency

The dedicated GitHub Actions workflow restores the existing market-data release snapshot. It does not call MOEX ISS or download historical candles again.
