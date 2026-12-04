# New Hypotheses Batch G — price response after a sharp move

Date: 2026-12-04
Branch: `experiment/market-pattern-discovery`
Status: preregistered; not tested or approved.
Data: persisted daily OHLCV snapshot only; no candle download; equities only.

## Research question
After an unusually large one-day move, does the subsequent three-session price path contain information beyond the size of the original shock? Focus on recovery speed, close sequence, range contraction, failed bounce and rebound deceleration. Do not reuse the original shock direction as an entry before the post-shock observation window is complete.

## Common event and execution rules
- Shock day: daily close-to-close return at or below training pooled q10 (downside) or at or above training pooled q90 (upside). Thresholds fitted on train only.
- Observe the next three instrument sessions after the shock. The event is only known at the close of the third post-shock session.
- Signal at that third close; enter at the next available instrument open; exit at close after H1/H3/H5/H10 sessions.
- One active trade per symbol and hypothesis/horizon; skip overlapping events. Purge trades whose exit crosses the assigned chronological split.
- All feature thresholds use training observations only. Do not use future test distributions.
- Report downside and upside shock families separately; no pooled direction.
- Costs: 10/20/30 bps round-trip. No portfolio CAGR without explicit allocation model.

## G01 — Recovery completion after downside shock
**Feature:** recovery fraction = (close at end of three-session observation - shock-day close) / (previous close before shock - shock-day close). Denominator must be positive and non-zero.
**Signal:** after downside shock, recovery fraction >= train q67 => LONG; <= train q33 => SHORT. Middle region is no signal.
**Question:** does the degree of recovery after a sharp fall predict continuation or reversal after the observation window?

## G02 — Three-session close sequence after downside shock
**Feature:** count rising close-to-close steps among the three post-shock sessions (0..3).
**Signal:** count >=2 => LONG; count <=1 => SHORT.
**Question:** is the simple sequence of closes informative beyond shock magnitude? Report both directions separately.

## G03 — Range contraction after downside shock
**Feature:** mean true range across the three post-shock sessions divided by pre-shock ATR20, where ATR20 is calculated only from sessions ending before the shock day.
**Signal:** ratio <= train q20 => SHORT continuation; ratio >= train q80 => LONG reversal. Middle region no signal.
**Question:** does unusually quiet trading after a sharp fall precede continuation or recovery? Both cells remain separate.

## G04 — Failed bounce after downside shock
**Feature:** maximum post-shock high over the three-session observation window, relative to shock-day close, divided by the pre-shock close-to-shock-close loss.
**Signal:** retracement fraction <= train q33 => SHORT; >= train q67 => LONG. Middle region no signal.
**Question:** does a weak or strong rebound after a sharp fall contain forward information? This is a close-of-window signal, not an intraday fill assumption.

## G05 — Rebound deceleration after downside shock
**Feature:** compare the third post-shock close-to-close return with the first post-shock return. Only define for positive first and positive cumulative three-session recovery.
**Signal:** third recovery return <= train q33 of the relative change => SHORT; >= train q67 => LONG.
**Question:** does a fading rebound predict renewed weakness, while an accelerating rebound predicts continuation of recovery?

## Falsification and reporting
- Compare each event cell with non-event control windows in the same symbol and split, matched on original shock magnitude, pre-shock ATR20 and market-proxy 20-session trend/volatility. Matching is a separate follow-up; this batch is a first screen, not proof of incremental edge.
- Report event counts, mean/median net bps, win rate, profit factor, symbol breadth (>=3 trades), concentration of positive P&L in top five trades, and 10/20/30 bps stress.
- Report train, 2025 validation, partial-2026 diagnostic separately; 2025/2026 have been inspected before and are not blind holdouts.
- Data quality: universe, last candle date, missing/duplicate/invalid OHLC, calendar unmapped dates.
- No live orders, broker integration, position sizing or capital allocation.

## Promotion rule
No candidate promoted from one positive horizon or period. Require stable direction and positive incremental matched-control advantage in later periods, adequate symbol breadth, cost resilience and limited outlier dependence. No evidence of 15% annualized portfolio return can be inferred from trade-level results.

## Planned execution
G01-G05 in one reproducible audit script/workflow using the persisted data snapshot. All five are untested until a successful run and report inspection.


## Audit status — completed, no promotion

- Full audit summary: [BATCH_G_AUDIT_BASELINE.md](BATCH_G_AUDIT_BASELINE.md).
- Successful workflow [#47279692631](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47279692631); tests/compile, persisted snapshot restore and audit passed; no new candle download.
- 39 usable equities; last candle 2026-12-03; 1,122 unmapped calendar dates; 0 invalid OHLC and 0 duplicates among included symbols.
- 1,880 eligible downside-shock windows; train-fitted downside shock q10 = -3.8777%.
- At H5 / 30 bps, G04 failed-bounce SHORT was +0.1 bps train, +39.0 bps 2025 and +41.7 bps partial 2026. Training expectancy is effectively flat; no matched controls. This is only a possible audit target, not a promoted candidate.
- Other H5 variants were inconsistent or negative across periods. No candidate accepted; no proof of stable 15% annualized portfolio return.
