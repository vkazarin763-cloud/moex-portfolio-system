# Price-action strategy pool (no technical indicators)

**Branch:** `experiment/multi-timeframe-research`  
**Status:** preregistered hypotheses; not yet backtested or approved for trading.

## Objective

Create a pool of genuinely different strategies based on raw OHLC price behavior. No EMA, SMA, RSI, MACD, ADX, ATR, Bollinger Bands, or other derived technical indicators. The initial strategy definitions use only open, high, low, and close. LONG and SHORT are specified separately and symmetrically where appropriate.

## Registered families

| ID | Family | Core idea | Initial timeframe |
|---|---|---|---|
| `failed_range_breakout` | False breakout / failed auction | Price breaches a prior range edge but closes back inside | Daily, hourly |
| `range_expansion_breakout` | Range expansion | Close breaks a 20-bar boundary on a wider-than-usual bar | Daily, hourly |
| `opening_gap_fade` | Overnight inventory correction | Large gap fails to hold by the close | Daily |
| `opening_gap_continuation` | Overnight information continuation | Large gap holds near the session extreme | Daily |
| `inside_bar_release` | Compression release | Break after an inside-bar pause | Daily, hourly |
| `two_bar_swing_reversal` | Local auction rejection | Undercut/overshoot followed by a close through the prior bar | Daily, hourly |
| `close_location_reversal` | Close-auction imbalance proxy | Extreme close followed by a rejection | Daily, hourly |
| `multi_bar_exhaustion` | Directional exhaustion | Large three-bar move followed by a reversal close | Daily, hourly |

Exact fixed definitions, entry timing, invalidation and risk notes are in `config/price_action_strategy_pool.json`.

## Test protocol

1. Audit raw candle integrity, missing bars, duplicate timestamps, session alignment and instrument coverage.
2. Signals use completed bars only; entry is the next available bar open. No same-bar execution or look-ahead.
3. No pyramiding. No parameter optimization. Each strategy has a fixed definition.
4. Evaluate LONG and SHORT independently, then combined only if both are valid.
5. Report commissions/slippage sensitivity at 5, 10 and 20 bps per side, trade count, win rate, profit factor, exposure, CAGR, max drawdown, annual slices and instrument breadth.
6. Use training and validation for screening. The 2026 period is reserved as an untouched test and must not influence variant selection. It is partial, so annualized figures are provisional.
7. A candidate must clear the 15% annualized net-return objective on untouched test, while also showing validation profitability, breadth across instruments and resilience to 20 bps/side costs. Passing is a research result, not a promise of future returns.

## Important limitations

- The currently stored archive is a bounded stock sample, not the full MOEX universe. Do not claim futures coverage unless actual futures candles are present and audited.
- Daily candles cannot validate intraday opening-range behavior; hourly tests must use causal session-aware grouping.
- A gap-based daily strategy must use exchange session opens, not arbitrary vendor timestamps.
- No borrow availability, short-sale restrictions, financing, taxes, corporate-action adjustments or market impact are assumed away; these must be disclosed.
- A 2026 partial-year test is not a full calendar-year validation.
- These strategies are hypotheses only. None is claimed profitable before a successful independent test.

## Data efficiency

Use the existing persisted market-data release snapshot. Do not download the five-year candle history again unless the audit demonstrates missing or corrupt source data.
