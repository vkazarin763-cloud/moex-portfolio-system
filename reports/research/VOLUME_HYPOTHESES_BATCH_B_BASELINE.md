# Volume Hypotheses Batch B — frozen research baseline

Branch: `experiment/market-pattern-discovery`  
Workflow: [run #47207030942](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47207030942)  
Artifact: `volume-hypotheses-batch-b-v1` (ID `15775585891`)  
Snapshot: existing persisted daily equities only; no candle download. Last candle: 2026-12-03.

## Method

- Four fixed hypotheses: B01 volume-climax reversal; B02 weak-volume breakout failure; B03 high-volume narrow-range absorption; B04 high-volume wide-range initiative.
- Rolling baselines use the previous 20 bars only; event signal is known at close, entry next session open, exit at close after H=1/3/5/10 sessions.
- One active trade per symbol and hypothesis; overlapping events are ignored.
- Costs are flat round-trip stress assumptions of 10/20/30 bps; table below shows 30 bps net.
- Periods: train through 2024; validation 2025; partial test 2026.

## Results at 30 bps

| Hypothesis | H | Train mean (n) | 2025 mean (n) | 2026 partial mean (n) | 2025 median | 2026 median | 2026 PF |
|---|---:|---:|---:|---:|---:|---:|---:|
| B01_volume_climax_reversal | 1 | -135.0 (633) | -57.8 (218) | -7.3 (216) | -52.3 | -15.6 | 0.94 |
| B02_weak_volume_breakout_failure | 1 | -61.2 (310) | -20.3 (140) | -51.2 (142) | -21.2 | -38.1 | 0.51 |
| B03_volume_surge_absorption | 1 | -15.7 (64) | -47.6 (20) | 48.9 (16) | -59.3 | -33.0 | 1.95 |
| B04_volume_surge_initiative | 1 | -51.2 (1562) | -78.9 (549) | 0.7 (609) | -66.7 | -22.0 | 1.01 |
| B01_volume_climax_reversal | 3 | -191.2 (556) | -73.4 (192) | -142.0 (198) | -48.0 | -121.5 | 0.48 |
| B02_weak_volume_breakout_failure | 3 | -77.6 (280) | 14.7 (133) | -67.8 (125) | 17.2 | -75.7 | 0.62 |
| B03_volume_surge_absorption | 3 | -14.2 (59) | -77.3 (19) | 169.4 (16) | -65.5 | -34.5 | 2.58 |
| B04_volume_surge_initiative | 3 | -24.9 (1239) | -10.7 (426) | -16.2 (478) | -30.0 | -21.7 | 0.92 |
| B01_volume_climax_reversal | 5 | -185.7 (518) | -86.2 (181) | -177.0 (180) | -37.7 | -107.7 | 0.52 |
| B02_weak_volume_breakout_failure | 5 | -63.5 (265) | 34.4 (122) | -101.1 (118) | 74.9 | -80.0 | 0.59 |
| B03_volume_surge_absorption | 5 | 24.0 (55) | -85.8 (18) | 133.5 (16) | -155.3 | 155.5 | 2.17 |
| B04_volume_surge_initiative | 5 | 3.9 (1092) | -32.0 (378) | 11.6 (411) | -47.7 | -6.3 | 1.05 |
| B01_volume_climax_reversal | 10 | -188.2 (450) | -40.7 (156) | -85.8 (154) | 90.2 | -120.7 | 0.79 |
| B02_weak_volume_breakout_failure | 10 | 3.9 (246) | 29.3 (114) | -9.3 (102) | 57.5 | -71.5 | 0.97 |
| B03_volume_surge_absorption | 10 | -91.1 (51) | 79.4 (16) | 92.7 (16) | 17.6 | 151.8 | 1.43 |
| B04_volume_surge_initiative | 10 | -47.3 (833) | -23.8 (303) | 64.4 (306) | -84.3 | 5.2 | 1.20 |

## Conclusion

No hypothesis is accepted. B01 is negative across all periods/horizons overall. B02 has occasional positive 2025 results at H3/H5/H10 but turns negative in the 2026 partial test. B03 has a few positive H10 means, but only 16 trades in each of 2025 and 2026 and no meaningful symbol breadth; H1/H3/H5 validation is negative. B04 is negative in train and 2025 at all horizons; H10 is positive only in partial 2026, with a negative 2025 median and weak breadth. This is not a robust, deployable edge.

## Data quality and limitations

- 39 equities included; one excluded for insufficient history. Snapshot ends 2026-12-03.
- Positive volume rows: 41,436; zero/negative volume rows: 0; missing/invalid volume rows: 0.
- Calendar coverage remains incomplete: 1,122 unmapped calendar dates; weekday fallback is used where needed.
- Per-instrument OHLC audit reports zero invalid bars and zero duplicates in this snapshot.
- 2026 is a partial, non-blind test and the pattern family is exploratory; multiple-testing risk remains.
- Volume units/quality may vary by instrument. Flat costs are assumptions, not measured execution costs.
- Dividends, corporate actions, spread, slippage, financing, borrow, taxes and market impact are not fully modelled.
- These are trade-level averages, not CAGR or portfolio drawdown. No allocation model, no futures, no live trading.

Baseline is frozen for comparison only; it is not an approved strategy.
