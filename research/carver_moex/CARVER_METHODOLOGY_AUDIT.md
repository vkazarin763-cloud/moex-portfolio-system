# Carver methodology audit for MOEX futures research

Status: methodology specification, not a trading strategy or production change.

## Scope and guardrails

- Research only on branch `research/robert-carver-moex`, PR #220 remains draft/open/unmerged.
- Instruments remain IMOEXF, CNYRUBF and USDRUBF.
- Public MOEX ISS data only; no paid data, broker access, orders or production changes.
- Existing `trend_20`, `trend_60`, `breakout_20` and `mean_reversion_20` outputs are retained as independent baselines. They are not labelled as Carver rules.

## Methodology distinction

The current binary price-change trend and breakout signals do not implement Carver's forecast framework. A faithful research proxy must separate:
1. raw trading-rule forecast;
2. risk/volatility normalisation;
3. forecast scalar calibration to a common scale;
4. forecast cap;
5. combination of rule forecasts;
6. conversion of combined forecast to risk-targeted contract positions.

A positive backtest result from one of the existing proxies is not evidence that the book's method has been reproduced.

## Evidence-backed elements to implement

### EWMAC trend forecast

Use exponentially weighted moving-average crossovers (EWMAC), not a binary sign of a fixed lookback return. Carver's own material describes the EWMAC volatility-normalisation stage as the fast EMA minus slow EMA divided by price volatility. The exact smoothing conventions and parameter set must be pinned in code and documented before results are generated.

Primary author source: https://qoppac.blogspot.com/2017/06/some-more-trading-rules.html

### Book example parameter set

The author's public `systematictradingexamples/ewmac.py` example (explicitly labelled chapter 7 / appendix B of *Systematic Trading*) uses daily data, EWMA spans `Lfast` and `Lslow = 4 × Lfast`, and an EWMA standard deviation of daily price changes with span 25. The author's companion `common.py` labels the fixed coefficients as Table 49: EWMAC(2,8)=10.6; (4,16)=7.5; (8,32)=5.3; (16,64)=3.75; (32,128)=2.65; (64,256)=1.87. The example uses the stitched futures price series, raw EWMAC = fast EWMA minus slow EWMA, divides by price-change volatility, multiplies by the rule scalar, and caps at +/-20.

Implementation convention: the new module uses adjusted EWMA weights and an unbiased weighted standard deviation, matching the default semantics of the author's legacy pandas example as closely as practical. This is documented as an implementation convention, not a claim that every initialization detail is specified in the book. Past forecasts are prefix-invariant and use no future observations.

### Forecast scaling

Carver describes scaling a raw rule forecast so its average absolute value is normally 10, then capping forecasts at +/-20. His detailed implementation discussion prefers a rolling/expanding median-based estimate for robustness, pools instruments when the rule is expected to be comparable across markets, and warns against estimating the scalar from too little history.

Primary author source: https://qoppac.blogspot.com/2016/01/pysystemtrader-estimated-forecast.html

Important causal requirement for this project: no future observations may contribute to a forecast scalar used at an earlier date. The book author's discussion of backfilling is not suitable for a strict causal backtest. Use expanding, past-only estimates and expose the warm-up period.

### Volatility and position sizing

The final forecast must not be mistaken for a position. Contract quantity requires instrument price volatility in RUB, exact MOEX contract multiplier/tick metadata, and a declared portfolio volatility target. The current one-contract fixed-size P/L screen does not implement portfolio volatility targeting or portfolio construction.

## Decisions still required before implementation

1. Confirm the exact EWMAC fast/slow variants and smoothing conventions against the user's edition of *Systematic Trading* (including any relevant page/table references). Do not silently substitute an internet paraphrase.
2. Confirm the price-volatility estimator and its span/decay convention.
3. Confirm whether the initial implementation is one rule per instrument or a combined forecast across EWMAC variants.
4. Choose and document an explicit annualised portfolio volatility target. Without account capital and risk target, report normalized forecasts and risk per contract rather than inventing account-level positions.
5. Establish whether three MOEX perpetual instruments are sufficient for meaningful forecast pooling/diversification. Their correlation and short history may make a Carver-style portfolio construction test inconclusive.
6. Confirm the exact MOEX funding sign/unit convention and preserve the already-tested cashflow formula.

## Data adequacy warning

The current funding-adjusted sample begins 2023-11-14. This is roughly three years of observations, and less for some instruments after warm-up. It is not enough to claim robust estimation of slow-rule forecast scalars or broad cross-market diversification. If the required minimum history is not available, mark the result as provisional rather than backfilling future information.

## Validation plan

- Add EWMAC raw forecast unit tests, including zero-crossing, direction, and causal behavior.
- Add volatility-normalisation tests and zero/near-zero volatility guards.
- Add forecast-scalar tests proving only past data is used; test median/pooled calculation and warm-up.
- Add +/-20 forecast cap tests.
- Add position-sizing tests using verified MOEX point value, lot volume and RUB volatility.
- Preserve the existing proxy results byte-for-byte or verify their metrics remain unchanged.
- Compare on identical OOS dates and funding/commission/tick-cost assumptions. Any parameter selection on this OOS interval is exploratory, not independent validation.

## Explicit non-claims

This audit is not a reproduction of every chapter or proprietary detail of *Systematic Trading*. It is a transparent implementation plan for the verifiable forecast and risk framework. It makes no claim of profitability and does not authorize live trading.
