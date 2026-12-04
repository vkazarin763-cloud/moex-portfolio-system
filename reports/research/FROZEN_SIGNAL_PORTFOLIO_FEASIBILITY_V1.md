# Frozen Signal Portfolio Feasibility v1

Date: 2026-12-04  
Workflow: [#47254047174](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47254038936)  
Artifact: `frozen-signal-portfolio-v1` (ID `15802592922`)  
Branch: `experiment/market-pattern-discovery`  
Status: feasibility experiment only; no strategy approval.

## Purpose

First combine the two frozen research candidates in an explicit portfolio simulator. The objective is to test whether separate trade-level edges translate into a portfolio return of at least 15% annualized after assumed costs. This is not a live system.

## Frozen signals

1. **E08 flat-continuation H5**
   - Three consecutive sessions with CLV >= +0.50 or <= -0.50.
   - Three-session cumulative close return classified using the frozen training-only q33/q67 thresholds.
   - Only the flat bucket; continue in the CLV direction.
   - Signal at close, entry next instrument-session open, exit after H5.
   - Thresholds refitted only on training events by the existing E08 function; no tuning in validation/test.

2. **False-breakdown SHORT H3**
   - Current low below the prior 20-session low, followed by a close back above that prior low.
   - Direction frozen SHORT; signal at close, entry next instrument-session open, exit after H3.
   - This is a counterintuitive direction for a bullish rejection event and remains a research-only hypothesis.

## Portfolio rules

- Existing persisted daily snapshot only; no candle download.
- 39 usable equities; one excluded for insufficient history.
- At most five simultaneous positions; each reserves at most 20% of NAV at entry.
- One active position per symbol across strategies; no leverage; unused cash stays idle.
- Fixed alphabetical tie-break for same-symbol/same-entry-date strategy collisions.
- Round-trip costs 10/20/30/50 bps, split equally between entry and exit, charged on original notional.
- Positions are marked daily using each instrument's available close; entry is next-session open and exit is the frozen horizon close.
- Short positions are hypothetical; no borrow availability, borrow fees or financing are modelled.
- Periods are evaluated separately; trades crossing period boundaries are excluded.

## Combined portfolio results

| Period | Cost | Annualized return | Max drawdown | Executed trades |
|---|---:|---:|---:|---:|
| Train (2021-12-06 to 2024-12-30) | 10 bps | +6.72% | -43.92% | 576 |
| Train | 20 bps | +2.74% | -44.19% | 576 |
| Train | 30 bps | -1.09% | -45.33% | 576 |
| Train | 50 bps | -8.31% | -51.00% | 576 |
| 2025 validation | 10 bps | +15.45% | -11.89% | 205 |
| 2025 validation | 20 bps | +10.87% | -12.42% | 205 |
| 2025 validation | 30 bps | +6.47% | -12.94% | 205 |
| 2025 validation | 50 bps | -1.80% | -13.99% | 205 |
| 2026 partial through Dec 3 | 10 bps | +43.28% | -14.38% | 234 |
| 2026 partial through Dec 3 | 20 bps | +36.28% | -15.34% | 234 |
| 2026 partial through Dec 3 | 30 bps | +29.63% | -16.30% | 234 |
| 2026 partial through Dec 3 | 50 bps | +17.27% | -18.17% | 234 |

## Single-strategy ablations at 30 bps

| Candidate | Train annualized | 2025 annualized | 2026 partial annualized |
|---|---:|---:|---:|
| E08 flat-continuation H5 | +6.82% | +0.02% | +21.06% |
| False-breakdown SHORT H3 | +5.53% | +16.75% | +18.15% |
| Combined | -1.09% | +6.47% | +29.63% |

Executed trades at 30 bps:
- E08 alone: 181 train / 77 in 2025 / 65 in 2026 partial.
- False-breakdown alone: 501 / 178 / 232.
- Combined: 576 / 205 / 234.

## Decision

**No stable 15% annualized portfolio has been demonstrated.**

- The combined portfolio is below 15% in train and 2025 at 30 bps, despite a strong partial-2026 result.
- At 50 bps, 2025 and train are negative; 2026 partial falls to +17.27%.
- The combined portfolio is worse than false-breakdown SHORT alone in 2025 (+6.47% versus +16.75%) and train (-1.09% versus +5.53%), but stronger in partial 2026 (+29.63% versus +18.15%). This is not evidence that combining the two is robust.
- E08 contributes almost nothing in 2025 at 30 bps (+0.02%) while being positive in partial 2026, suggesting period/regime sensitivity.
- The training-period drawdown is very large (about -45% for the combination), which is unacceptable without further risk controls and validation.
- 2025 and 2026 are not independent blind holdouts: both candidates were selected after broad exploration that had already inspected those periods. The 2026 sample is partial.
- The model uses a fixed 5-slot / 20%-per-slot convention, not a recommended allocation. It omits dividends, corporate actions, taxes, market impact, ticker-specific costs, short borrow/financing, and interest on cash. Session mapping remains incomplete (1,122 unmapped calendar dates).
- The portfolio is equities-only; no futures are included.

## Next step

Do not optimize the two candidate rules on these same periods. Before any further portfolio construction, perform a **selection-bias and benchmark audit**:
1. Compare with cash and a transparent equal-weight market proxy over identical dates.
2. Run each candidate and the combination with strict symbol/year contribution and outlier concentration analysis.
3. Stress the slot cap and costs only as pre-registered sensitivity checks, not as a way to tune toward 15%.
4. Require a genuinely future holdout or a new untouched time period before treating any result as evidence of repeatable performance.

Research only. No broker connection, live orders, leverage or real-money deployment.
