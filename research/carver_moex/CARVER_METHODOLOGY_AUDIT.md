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


## Portfolio construction and position sizing: verified from author-maintained code

Sources checked:
- Robert Carver's explanation of forecast and instrument weights, correlations and diversification multipliers: https://qoppac.blogspot.com/2016/01/correlations-weights-multipliers.html
- Author's resource page mapping the book chapters to spreadsheets and code: https://www.systematicmoney.org/systematic-trading-resources
- Maintained implementation: https://github.com/pst-group/pysystemtrade
- Position sizing implementation: https://github.com/pst-group/pysystemtrade/blob/master/systems/positionsizing.py
- Portfolio implementation: https://github.com/pst-group/pysystemtrade/blob/master/systems/portfolio.py
- IDM implementation: https://github.com/pst-group/pysystemtrade/blob/master/sysquant/estimators/diversification_multipliers.py
- Configuration defaults: https://github.com/pst-group/pysystemtrade/blob/master/sysdata/config/defaults.yaml

### Forecast combination correction

The previous equal-weight arithmetic mean of six EWMAC rules is not a verified reproduction of Carver's full combination procedure. The author framework first applies forecast weights, then a forecast diversification multiplier based on forecast correlations, and then caps the combined forecast. The author's resource page identifies the book's chapter 8 forecast-weight and diversification-multiplier spreadsheets. The current MOEX equal-weight combination must remain labelled a provisional comparison only.

### Position sizing formula

The author-maintained implementation makes the calculation explicit:

- Annual cash volatility target = notional trading capital × annual percentage volatility target / 100.
- Daily cash volatility target = annual cash volatility target / 256 business days.
- Instrument daily value volatility in account currency = instrument block value × daily percentage price volatility × FX conversion.
- Average subsystem position (the number of contracts corresponding to a combined forecast of +10) = daily cash volatility target / instrument daily value volatility.
- Subsystem position = average subsystem position × combined forecast / 10.
- Portfolio notional position = subsystem position × instrument weight × instrument diversification multiplier (IDM).
- Actual position can then be adjusted by the capital multiplier. Contract positions are finally rounded/buffered according to execution rules.

The code's block value is underlying denominator price × value of a 1% price move × 0.01. For MOEX futures, this must be mapped carefully to the verified RUB value of a one-point move per contract. The project's current point values (10 RUB/point for IMOEXF, 1,000 RUB/point for CNYRUBF and USDRUBF) are suitable inputs only after verifying the price-volatility units are in the same price-point convention.

### Instrument weights and IDM

The author's maintained defaults currently use a handcraft method for instrument weights, with estimated weights available as a separate option. The estimation machinery supports methods such as bootstrap and shrinkage, but these are estimates, not universal fixed weights that can be copied to any three-instrument universe. The author blog explicitly discusses handcrafting as a distinct method and notes that optimisation depends on the selected markets, correlations, sample, and costs.

For estimated IDM, the implementation uses the instrument correlation matrix and the current instrument weights:

IDM = min(1 / sqrt(wᵀ C w), 2.5)

where w is the vector of instrument weights summing to one and C is the instrument return correlation matrix. Missing/insufficient correlation information falls back to 1.0 in the implementation. The estimated IDM series is smoothed with an EWMA span of 125 business days. The defaults also allow a fixed IDM; the default fixed value is 1.0 when estimates are disabled.

### What can and cannot be calculated for the current MOEX universe

The three perpetuals are not assigned Carver instrument weights yet. We must not silently set them to one-third each and call that book-compliant. The book's handcrafting approach requires explicit judgements about instrument groups and relative diversification; an estimated alternative requires a defensible correlation history and a specified estimation procedure. Three instruments with only a short common history make the latter provisional.

No account-level contract quantities can be calculated until the user supplies or explicitly approves notional capital and annual portfolio volatility target. The author code's example defaults (capital and volatility target) are software defaults, not user instructions and must not be copied into this project.

### Implementation status

- Verified the formula chain against the author-maintained code.
- No portfolio weights, IDM, target capital, target volatility, or contract positions have been fabricated.
- No position sizing is enabled in the MOEX backtest.
- Next implementation should be a pure, unit-tested calculation layer accepting explicit weights, correlations, capital, volatility target, FX and contract-value inputs. It should emit diagnostics and fail closed when any required input is missing. Only after independent input approval should it be connected to the research backtest.


## Handcrafted instrument weights: book rules recovered

Primary book reference checked: *Systematic Trading*, Chapter 4 (Table 8, group weights), Chapter 11 (instrument weights and IDM), Chapter 15 (Tables 46-48, worked futures portfolio), and Appendix C (Tables 50-55). A searchable copy was used only to verify the rules and page/table references; the user's own edition remains the preferred reference if edition differences matter.

### Verified handcraft procedure

- Group similar instruments bottom-up, using asset class and expected return correlations.
- Assign weights within each group using the book's Table 8 patterns:
  - one asset: 100%;
  - two assets: 50% each;
  - any number with identical correlations: equal weights;
  - four or more with non-identical correlations: split into smaller/more homogeneous groups;
  - three assets: use the matching Table 8 correlation pattern and its corresponding weights.
- Then allocate across groups using the same logic, multiplying within-group and across-group weights to get final instrument weights.
- For a dynamic systematic strategy, if only the book's indicative instrument-return correlations are available, use 0.7 × those correlations as a rough proxy for subsystem-return correlations. If back-tested subsystem-return correlations are available, use those directly.
- Floor negative estimated correlations at zero before calculating diversification, and cap IDM at 2.5.
- Do not adjust instrument weights for small apparent Sharpe differences without strong evidence. The book warns against noisy performance-based optimisation.

Book's worked futures example (Chapter 15) groups instruments first by asset group and then asset class; its FX future is a separate asset group from equities, rates and commodities. The example uses handcrafting rather than optimising weights from a single backtest.

### Provisional mapping to the three MOEX perpetuals (not yet approved as production weights)

A transparent first hypothesis is:
- IMOEXF: equity-index group, one instrument within that group.
- CNYRUBF and USDRUBF: FX group, two instruments within that group.
- If the two groups are treated as similarly distinct at the top level, Table 8 gives 50% to the equity-index group and 50% to the FX group. Within FX, the two instruments receive 50% each. This yields a *candidate* 50% / 25% / 25% allocation.

This is a structural handcraft illustration, not yet a final Carver allocation. Two cautions prevent promotion to a verified portfolio:
1. The book's within-FX rule-of-thumb correlation (Table 54) is for different FX rates against USD within the same region. CNYRUBF and USDRUBF are both quoted against RUB, so this is analogous but not an exact match to the table's definition.
2. The book's 0.7 adjustment applies to underlying instrument correlations as a proxy for dynamic subsystem-return correlations. We have not yet built a complete, cost-adjusted, out-of-sample EWMAC subsystem return series for all three MOEX instruments.

The equity-index versus FX cross-group indicative correlation in Table 50 is 0.1; the dynamic-system proxy would be 0.07. The same-region FX pair indicative correlation in Table 54 is 0.75; mechanically applying the dynamic 0.7 factor gives 0.525, but this is only an analogy for the RUB-quoted pair, not a directly specified Carver input.

If one uses those provisional correlations with candidate weights (0.50, 0.25, 0.25), the formula gives an illustrative IDM of approximately 1.45 before the 2.5 cap. This number is a sensitivity illustration only and must not be used in a backtest or sizing decision until the FX correlation proxy is justified or replaced with measured subsystem-return correlations.

### What must happen before these weights become usable

1. Build the actual EWMAC subsystem daily return streams for each MOEX perpetual, with forecast weighting/combination, point values, official funding, commissions, roll/contract mechanics where applicable, and conservative execution costs.
2. Use a strictly out-of-sample or expanding-window correlation estimate of those subsystem returns, or explicitly retain the book's rule-of-thumb correlation approach with its limitations.
3. Compare the candidate 50/25/25 structure with plausible alternative groupings as a robustness audit, not by selecting the best-performing weights.
4. Calculate IDM from the chosen correlation matrix and weights, with negative correlations floored at zero and the 2.5 cap.
5. Keep all quantities disabled until the user supplies/approves capital and annual volatility target.

No final MOEX instrument weights or IDM have been written into the backtest configuration.


## Subsystem-return correlation gate: correction and next dependency

The book's Chapter 8 and Chapter 11 distinguish forecast diversification from instrument diversification:
- Forecast diversification multiplier (FDM) is calculated from correlations between the component rule forecasts. The weighted average rule forecast is multiplied by FDM, then capped at +/-20.
- Instrument diversification multiplier (IDM) is calculated from correlations between instrument trading subsystem returns, not from correlations between raw instrument prices or forecast levels.
- For a dynamic system, if using Appendix C instrument-return correlation heuristics instead of measured subsystem-return correlations, Carver suggests multiplying those correlations by 0.7. If measured subsystem returns are available, use them directly.
- The book explicitly recommends that back-tested subsystem returns used for correlation estimation be after costs and ideally rolling out-of-sample.

### Current implementation gap

The current EWMAC history helper averages six individually scaled/capped EWMAC forecasts equally, but does not calculate the forecast correlation matrix or FDM. Therefore:
- This combined forecast is a provisional research proxy, not the complete Carver combined forecast.
- Any return series or instrument correlation derived from it must be labelled provisional and must not be used as a final Carver IDM input.
- The next required step is to implement the rule forecast weights and FDM from the six forecast histories, with causal/expanding or rolling out-of-sample correlation estimates and a 2.5 cap.
- Only after that should the project generate cost- and funding-adjusted daily subsystem return series, then estimate instrument correlations on common dates and separately on OOS dates.
- No weights, IDM, contract positions, or live execution should be activated as part of this diagnostic.

The correlation diagnostic must retain a transparent daily ledger: date, prior-day forecast, position convention, price P/L, official funding cashflow, Finam sell commission, execution-cost proxy, net subsystem return, and inclusion/OOS flags. Any fractional normalized position used solely to estimate correlations must be labelled a research normalization, not an executable contract quantity.


## Forecast diversification multiplier (FDM): verified formula and implementation

Book source: *Systematic Trading*, Chapter 8 (combined forecasts) and Appendix D (forecast diversification calculation). The rule is: use positive forecast weights summing to one; calculate the weighted average of already capped component forecasts; multiply by FDM; cap the combined forecast at +/-20. FDM is 1/sqrt(w' C w), capped at 2.5. Negative estimated forecast correlations are floored at zero to avoid unstable excessive multipliers. Carver prefers pooling forecast correlation information across instruments when estimating FDM.

The author's maintained `pysystemtrade` defaults provide an implementation reference for forecast correlations: pool instruments, sample weekly, expanding estimation, exponential weighting, 250-observation EW lookback, minimum 20 observations, floor correlations at zero, and smooth the resulting diversification multiplier with EWMA span 125 in business-day space. Because this research helper emits weekly FDM observations, it now converts the 125-business-day decay to an equivalent five-session weekly EWMA step (approximately a 25-week span). This is an approximation: holiday-shortened weeks are not represented with exact daily elapsed-session decay. These are software implementation defaults, not all explicit book constants; they are documented as an implementation convention for this research branch, not asserted as exact book requirements.

Added `carver_forecast_combination.py` with:
- Pairwise Pearson correlation matrix for pooled forecast observations.
- Negative off-diagonal correlation flooring at zero.
- Validated FDM formula and 2.5 maximum.
- Weighted forecast combination followed by FDM and +/-20 cap.
- Causal expanding FDM estimator: the FDM applied at observation t uses only prior pooled weekly observations, with warm-up fallback 1.0 and weekly smoothing converted from the author's 125-business-day span.

Important scope limitation: the current module is a tested calculation layer only. It is not yet connected to the MOEX forecast history or backtest. The caller must provide weekly pooled forecast rows in consistent instrument/date order and decide the approved pooling/sample convention. No forecast FDM values or subsystem returns are being reported yet. The earlier equal-weight forecast series remains explicitly provisional until the causal FDM stage is wired and audited.


## Instrument correlation estimator: public implementation defaults pinned

The instrument correlation estimator is distinct from forecast-rule correlation used for FDM.

Verified against the author's current `sysdata/config/defaults.yaml` and implementation:
- `instrument_correlation_estimate.frequency = "W"`: convert daily subsystem P/L into cumulative index levels, forward-fill the index, sample Sunday week-end levels, then difference to weekly returns.
- `using_exponent = True`, `ew_lookback = 25`, `min_periods = 20`: exponentially weighted pairwise correlations over weekly observations.
- `date_method = "expanding"`, while `correlation_over_time` retains its default `interval_frequency = "12M"` (implemented as 365 calendar days): refit correlation matrices annually using all history available before each boundary, then hold each estimate until the next refit. This is not a new matrix every week.
- `cleaning = True`: missing correlations for active pairs are replaced by the average available off-diagonal correlation; inactive pairs use the 0.99 fallback.
- `floor_at_zero = True`: apply the zero floor after cleaning.
- `instrument_div_mult_estimate.ewma_span = 125`: smooth the resulting IDM in daily business-day space; `dm_max = 2.5`.

The research implementation now produces weekly EWMA correlation diagnostics and annual expanding snapshots with the same fitting cadence, missing-correlation cleaning and zero floor. It does not yet smooth or calculate IDM because final instrument weights are not approved. No IDM is applied to positions.

Primary source files:
- https://github.com/pst-group/pysystemtrade/blob/master/sysdata/config/defaults.yaml
- https://github.com/pst-group/pysystemtrade/blob/master/sysquant/estimators/correlation_over_time.py
- https://github.com/pst-group/pysystemtrade/blob/master/sysquant/estimators/exponential_correlation.py
- https://github.com/pst-group/pysystemtrade/blob/master/sysquant/estimators/correlations.py
- https://github.com/pst-group/pysystemtrade/blob/master/sysquant/estimators/diversification_multipliers.py

These are current author-maintained software defaults and implementation conventions, not a claim that every value is a literal constant in the book.
