# New Market Hypothesis Backlog

Status: untested ideas. No hypothesis below is a strategy or a claimed edge.
Scope: use the already stored daily OHLCV equity snapshot first; do not download candles again. LONG and SHORT both remain in scope. Futures are not covered by this dataset.

## Batch A — price structure and path dependency

| ID | Hypothesis | Operational test idea | Main falsification |
|---|---|---|---|
| HYP-A01 | A failed recovery after several lower highs predicts continuation lower. | Count 2–5 consecutive lower highs; price attempts to reclaim prior close/swing level but closes below it; test SHORT at next open over 1/3/5 sessions. Mirror for LONG. | Compare with matched unconditional days and trend/volatility-matched controls. |
| HYP-A02 | A large range followed by a narrow inside day often precedes directional release, with the inside-day close location selecting direction. | Define inside day strictly from high/low containment; stratify close location into train-only quantiles; test both sides. | Require validation and untouched-test consistency; account for overlapping signals. |
| HYP-A03 | Repeated rejection of the same price zone is more informative than a single wick. | Detect >=2 tests of rolling high/low zone within a tolerance derived from past range; measure subsequent breakout/reversal. | Test several tolerances only on training data; penalize multiple testing. |
| HYP-A04 | A gap that is only partially filled and then rejected predicts continuation; a fully filled gap predicts fade. | Separate opening gap size, maximum intraday fill proxy from daily OHLC, and close relative to open/prior close. | Daily OHLC cannot reveal intraday sequence; reject any definition that assumes unknowable ordering. |
| HYP-A05 | A close near the extreme after a multi-session directional run predicts exhaustion or continuation depending on prior range expansion. | Combine run length, cumulative return, range expansion and close location; test both LONG/SHORT. | Compare against each component alone and matched controls. |

## Batch B — volume and participation

| ID | Hypothesis | Operational test idea | Main falsification |
|---|---|---|---|
| HYP-B01 | A volume climax with a weak close signals absorption and short-term reversal. | Volume/median-volume ratio from past-only data; large range; close in opposite half of range after a multi-day move. | Remove top 1% returns; test median trade return and symbol breadth. |
| HYP-B02 | Price moves on falling volume are more likely to reverse than moves with expanding participation. | Compare return direction and rolling volume trend; test conditional forward returns. | Control for instrument liquidity and volatility; no future volume in features. |
| HYP-B03 | A volume surge without range expansion signals absorption; surge plus range expansion signals initiative. | Compare volume spike with current range relative to past range distribution; classify both regimes. | Require distinct effects after controlling for volatility regime. |

## Batch C — cross-sectional and market-relative structure

| ID | Hypothesis | Operational test idea | Main falsification |
|---|---|---|---|
| HYP-C01 | A stock that underperforms the cross-section during a market up-day and fails to recover next session has persistent relative weakness. | Same-date cross-sectional return ranks and breadth; form relative-strength/weakness events using only contemporaneous data. | Use point-in-time available universe where possible; check symbol breadth and survivorship bias. |
| HYP-C02 | Extreme dispersion across stocks predicts stronger next-session cross-sectional mean reversion. | Calculate same-date cross-sectional return dispersion and rank; test long weak/short strong basket as event-level pair spread. | Separate market beta from relative spread; do not claim portfolio CAGR without explicit basket model. |
| HYP-C03 | Leadership rotation matters: recent leaders that abruptly lose relative strength may mean-revert. | Rolling past-only relative returns; detect rank deterioration over 2–5 sessions. | Compare with momentum continuation and market-regime controls. |

## Batch D — volatility and regime transitions

| ID | Hypothesis | Operational test idea | Main falsification |
|---|---|---|---|
| HYP-D01 | Volatility contraction after a directional move increases odds of a continuation breakout. | Past-only range/volatility contraction after positive/negative cumulative return; breakout trigger and both directions. | Compare with contraction without prior trend and with matched volatility controls. |
| HYP-D02 | A volatility shock followed by failure to make a new extreme predicts reversal. | Detect shock relative to trailing distribution, then next-session failure to extend high/low; enter only after confirmation close. | Ensure signal timing is feasible; no same-bar look-ahead. |
| HYP-D03 | The same price pattern behaves differently in trending vs range-bound regimes. | Define regime using past-only trend efficiency and rolling range; test interaction, not standalone indicator optimization. | Regime labels frozen from past data; require enough events in each regime. |

## Research protocol for every hypothesis
1. Specify event, direction logic, signal timestamp, entry and exit before looking at test results.
2. Derive thresholds from training data only; never select candidates using untouched test.
3. Use chronological train/validation/test with purging; report sample counts.
4. Evaluate LONG and SHORT separately; use non-overlapping trades for trade audits.
5. Stress 10/20/30 bps round-trip costs; report mean, median, win rate, profit factor, symbol/year breadth and concentration.
6. Compare against simple matched controls and a naive baseline.
7. Report data coverage, unmapped sessions, missing rows, duplicates and invalid OHLC.
8. Keep candidate discovery separate from frozen confirmation. Correct for multiple testing / post-hoc selection.
9. No portfolio CAGR claim without a declared concurrency/capital model. No live trading or broker integration.
10. A candidate advances only if it survives out-of-sample, costs, symbol/year stability and concentration checks. The user target remains >=15% annualized after costs, but trade expectancy alone cannot establish it.


## Batch E — new microstructure and price-path hypotheses

Detailed definitions, execution timing, falsification criteria and priority order are saved separately:
[NEW_HYPOTHESES_BATCH_E.md](NEW_HYPOTHESES_BATCH_E.md).

New candidates:
- E01 overnight gap continuation versus fade
- E02 overnight / intraday return leadership
- E03 failed overnight gap acceptance
- E04 market breadth thrust and breadth-price divergence
- E05 directional deceleration after a multi-session run
- E06 price-volume disagreement at the close
- E07 cross-sectional dispersion compression after a shock
- E08 multi-session close-location persistence

These are proposed hypotheses only; none is a strategy or a claimed edge.


## Status update — deferred A03–A05 / D01–D03 first audit completed

- Full report: [DEFERRED_HYPOTHESES_A03_A05_D01_D03_BASELINE.md](DEFERRED_HYPOTHESES_A03_A05_D01_D03_BASELINE.md).
- Workflow [#47256333791](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47256333791) succeeded: tests, compile, persisted snapshot restore, audit and artifact upload all passed; no new candle download.
- A03 support/resistance rejection: rejected; negative means in both 2025 and partial 2026 at all tested horizons.
- A04 partial gap-fill/rejection: not testable from daily OHLC because intraday path ordering is unknown; requires intraday data. Not counted as a failed hypothesis.
- A05 continuation/exhaustion: rejected; apparent positive cells switch by period and are not robust.
- D01 volatility contraction after directional move: rejected; 2025 is negative across horizons and partial-2026 positives at H5/H10 do not confirm it.
- D02 volatility shock then failed extension: rejected; mostly negative, with H10 changing from +96.2 bps in 2025 to -133.4 bps in partial 2026 at 30 bps costs.
- D03 pattern/regime interaction: diagnostic stratification completed; no stable regime cell across train, 2025 and partial 2026. No promotion.
- 39 usable equities; last candle 2026-12-03; 1,122 unmapped calendar dates. Thresholds were fitted on train only. Costs stressed 10/20/30 bps; headline report shows 30 bps.
- **Decision: no candidate promoted; no evidence of a stable 15% annualized portfolio.** This is a first screen, not matched-control confirmation; 2025/2026 were previously inspected and 2026 is partial.
