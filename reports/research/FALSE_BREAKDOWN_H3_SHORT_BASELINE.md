# False Breakdown H3 SHORT Audit Baseline

Status: research candidate only; NOT an approved trading strategy.

Frozen candidate:
- Event: `false_break_down_20` — the bar trades below the prior 20-session low, then closes back above that prior low.
- Trading direction: SHORT, selected from training-period event returns only.
- Horizon: 3 sessions.
- Signal at close; entry at next open; exit at close after 3 held sessions.
- Non-overlapping per instrument: ignore new signals while a position is open.
- Cost assumption: 30 bps per completed round trip (stress checks also at 10 and 20 bps).
- Dataset: stored daily equity snapshot only; 39 instruments, one excluded for insufficient history. No futures.
- No new candle download was needed.

## Observed results at 30 bps

| Period | Trades | Mean net/trade | Median net/trade | Win rate | Profit factor | Symbol breadth |
|---|---:|---:|---:|---:|---:|---|
| 2025 validation | 357 | +36.27 bps | +33.11 bps | 53.2% | 1.30 | 11/18 symbols with >=10 trades positive |
| 2026 partial test | 372 | +88.50 bps | +78.10 bps | 61.0% | 1.75 | 16/18 symbols with >=10 trades positive |

At 10/20 bps the 2026 test mean was +108.5/+98.5 bps per trade respectively. These are trade-level averages, NOT CAGR or portfolio returns.

## Critical interpretation and caveats
1. The pattern family was chosen after earlier exploratory work that included 2026 diagnostics. Therefore this is post-hoc / multiple-testing exposed, not a fully blind independent test.
2. The event name can be misleading: it is a bullish rejection of a prior low, while the training-selected trading direction was SHORT. Verify event semantics and direction alignment before further claims.
3. 2026 is partial through 2026-12-03.
4. Calendar mapping is incomplete: 1,122 unmapped calendar dates; weekday fallback was used. Do not claim perfect MOEX session alignment.
5. The 30 bps cost is an assumption, not measured spread/fees/slippage. Borrow, financing, taxes, market impact and corporate actions are not fully modelled.
6. No capital allocation or concurrency model was specified, so no portfolio CAGR or overall portfolio drawdown is reported.
7. Positive results justify further falsification and stability checks only. They do not prove the 15% annualized target and do not authorize live trading.

## Next mandatory checks
- Freeze this exact H3 SHORT rule; do not reselect its direction or thresholds.
- Split results by calendar year and symbol.
- Leave-one-symbol-out concentration analysis.
- Check whether a few large winners dominate total P&L.
- Reconcile event definition, direction sign, entry/exit indexing and costs.
- Retain 10/20/30 bps stress results.
- Keep this file immutable as a comparison baseline; new experiments go in separate reports.
