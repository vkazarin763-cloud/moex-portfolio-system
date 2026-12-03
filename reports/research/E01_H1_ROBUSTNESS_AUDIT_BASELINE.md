# Frozen E01 H1 Robustness Audit — v1

Status: **E01 is not approved; its apparent edge fails delayed-entry testing.**
Workflow: [run #47211271910](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47211271910) (successful tests, data restore and audit).
Commit: `1d3b34505e12fc85add5cee59e2543ca73915525`.
Artifact: `e01-h1-robustness-audit-v1` (ID `15776154374`, expires 2027-01-02).
Branch: `experiment/market-pattern-discovery`.

## Protocol

- Frozen candidate: fade absolute overnight gaps at or above the 80th percentile, H1.
- Reused stored daily OHLCV; no new candle download.
- 39 usable equities; one excluded for insufficient history.
- Last candle: 2026-12-03. Calendar coverage incomplete: 1,122 unmapped dates; no duplicates or invalid OHLC in the stored audit. Weekend filtering/fallback remains imperfect.
- Pooled threshold: 0.81037% absolute gap, fitted only on observations through 2024-12-31 (22,849 observations).
- Per-symbol threshold: each instrument's own training-only q80, requiring at least 100 training observations. 34 symbols qualified; the remaining symbols were excluded from that variant.
- One active trade per symbol at a time. Baseline positions close same day; delayed entries are spaced to avoid overlapping trades.
- Costs: 10, 20, 30, 50, 75 and 100 bps per round trip.
- Fade direction: positive gap -> SHORT; negative gap -> LONG.

## Critical execution test

At 30 bps assumed round-trip costs, pooled threshold:

| Entry assumption | Train mean / median | 2025 mean / median | 2026 partial mean / median |
|---|---:|---:|---:|
| Same-day open (optimistic baseline) | +25.0 / +55.1 bps | +29.3 / +48.9 bps | +42.4 / +48.0 bps |
| Wait for signal-day close | -33.0 / -13.4 bps | -28.8 / -30.0 bps | -28.3 / -30.0 bps |
| Wait for next session open | -6.4 / +6.0 bps | -12.3 / -16.1 bps | -7.6 / -13.2 bps |

The original positive result requires assuming entry at the opening price even though the gap is only observable at the open. When entry is delayed to a price that can be observed after the signal, the effect disappears or turns negative in all periods. Daily bars cannot resolve the exact intraday timing, so this is not tick-accurate execution proof, but it is a strong warning against the original result.

## Pooled threshold — same-day open baseline

At 30 bps:
- Train: 4,534 trades, mean +25.0, median +55.1 bps, win rate 59.7%, profit factor 1.18; 18/34 sufficiently active symbols positive.
- 2025: 1,187 trades, mean +29.3, median +48.9 bps, win rate 59.4%, PF 1.35; 20/29 symbols positive.
- 2026 partial: 852 trades, mean +42.4, median +48.0 bps, win rate 59.6%, PF 1.38; 15/21 symbols positive.

At 50 bps, means remain +5.0 / +9.3 / +22.4 bps for train / 2025 / 2026 partial. At 75 bps they turn negative: -20.0 / -15.7 / -2.6 bps. At 100 bps: -45.0 / -40.7 / -27.6 bps.

Leave-one-symbol-out on this optimistic same-day-open baseline remains positive at 30 bps for every single-symbol deletion:
- Train mean range: +17.1 to +27.7 bps.
- 2025: +21.2 to +37.1 bps.
- 2026 partial: +36.4 to +48.3 bps.

This says no single ticker alone explains the pooled average, but does not fix the execution-timing flaw.

## Per-symbol q80 threshold — same-day open baseline

At 30 bps:
- Train: 4,541 trades, mean +16.4, median +33.7 bps; 18/34 sufficiently active symbols positive.
- 2025: 1,028 trades, mean +30.7, median +47.2 bps; 21/33 positive.
- 2026 partial: 691 trades, mean +19.8, median +18.3 bps; 16/28 positive.

Per-symbol thresholds reduce the 2026 partial mean from +42.4 to +19.8 bps. They do not rescue delayed entry: at next-open entry and 30 bps, means are -1.2 / -16.4 / -15.9 bps for train / 2025 / 2026 partial.

## Decision

**Reject E01 as a tradable strategy in its current form.** The attractive pooled result is dependent on an optimistic opening-price fill. Do not tune thresholds or add filters to rescue it on the same 2025/2026 sample; that would add selection bias. Keep the report as a negative execution audit and move on to other pre-registered hypotheses. Revisit only if intraday/auction data becomes available to test a genuinely executable entry rule.

## Limitations

2026 is partial through 2026-12-03 and is not a blind independent test after the wider exploratory programme. Daily OHLC cannot model opening-auction fills or the exact moment the gap is known. Costs are flat assumptions, not measured spreads or slippage. Survivorship bias may remain. Calendar coverage incomplete. Dividends, corporate actions, borrow, financing, taxes and market impact are not fully modelled. Trade expectancy is not portfolio CAGR/drawdown; no allocation or concurrency portfolio model. Equities only; no futures. Research only; no broker access, live orders, capital allocation or position sizing.
