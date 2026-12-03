# Market Breadth Hypotheses Batch E04 — baseline

Status: **no accepted strategy**. Exploratory baseline only; not a trading recommendation.

- Workflow run: [#47212056588](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47212056588)
- Artifact: [market-breadth-batch-e04-v1](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47212056588/artifacts/15777836256)
- Branch: `experiment/market-pattern-discovery`
- Commit: `63608df87ab33b82b834b394c2f04431c2634453`
- Script: `scripts/market_breadth_batch_e04.py`
- Tests: `tests/test_market_breadth_batch_e04.py`
- Workflow: `.github/workflows/market-breadth-batch-e04.yml`

## Data and method

- 39 usable equities; 1,247 dates with at least 10 valid symbols.
- Uses the persisted daily OHLCV release snapshot; no fresh candle download.
- Market proxy: cross-sectional median of available per-symbol close-to-close returns; **not** the official MOEX index.
- Breadth: fraction of available symbols with positive daily close-to-close return.
- Signal is known at close; entry at next available instrument open; exit at close after H instrument sessions.
- One active trade per symbol per hypothesis; horizons H1/H3/H5/H10.
- Round-trip assumed costs: 10/20/30 bps; headline figures below are at 30 bps.
- Chronological periods: train through 2024-12-31; validation 2025; partial diagnostic 2026.

## Hypothesis definitions

### E04A — breadth thrust continuation
Breadth crosses from <=30% to >=70%, or from >=70% to <=30%, within 1–3 union dates. Follow the direction: bullish thrust LONG, bearish thrust SHORT.

### E04B — breadth/price divergence reversal
Cumulative market-proxy level reaches a 20-date high while breadth is below 70% => SHORT; reaches a 20-date low while breadth is above 30% => LONG. The 70%/30% thresholds are fixed, pre-registered weak/non-confirming breadth thresholds. Proxy is not an official index.

## Results at 30 bps

Mean net trade return, bps (trade count in parentheses).

| Hypothesis | Horizon | Train | 2025 validation | 2026 partial |
|---|---:|---:|---:|---:|
| E04A | H1 | -25.6 (4,255) | -22.2 (2,533) | -35.5 (2,144) |
| E04A | H3 | -24.0 (2,805) | -36.8 (1,561) | -127.1 (1,209) |
| E04A | H5 | -30.6 (2,182) | -69.5 (1,224) | -118.1 (936) |
| E04A | H10 | +96.0 (1,505) | -111.2 (741) | +91.3 (584) |
| E04B | H1 | -48.7 (1,806) | +15.3 (370) | -46.3 (740) |
| E04B | H3 | -118.1 (1,444) | +102.0 (370) | -78.6 (623) |
| E04B | H5 | -94.8 (1,232) | +44.9 (334) | -125.8 (507) |
| E04B | H10 | -96.6 (962) | +76.1 (298) | -127.7 (390) |

## Interpretation

- **E04A rejected in current form.** H1/H3/H5 are negative in all three periods. H10 changes sign between train, validation and partial test; this is not stable.
- **E04B rejected in current form.** Validation 2025 is positive across all horizons, but train and 2026 partial are negative at every horizon. The apparent 2025 effect does not generalize.
- No evidence of a stable edge after assumed 30 bps costs. Neither hypothesis approaches a defensible 15% annualized portfolio return claim.
- The large number of trades is not independent evidence: trades cluster around the same market-wide events and share market exposure. Per-trade means are not portfolio CAGR.

## Quality and limitations

- Four unit tests passed, including breadth construction, direction mapping, divergence detection and next-open entry timing.
- The workflow restored the existing persisted market-data snapshot; it did not download new candles.
- 2026 is partial and is not a blind independent test. Multiple hypothesis exploration creates selection bias.
- Market proxy is an equal-symbol median; membership and availability vary. Calendar mapping is incomplete (previous snapshot audit: 1,122 unmapped calendar dates); union-date alignment is not guaranteed.
- Assumed flat costs are not measured execution costs. Spread, slippage, financing, borrow, dividends, corporate actions, taxes and market impact are not fully modelled.
- Universe contains 39 equities and may have survivorship bias; futures excluded.
- No allocation/concurrency model: no portfolio CAGR, portfolio drawdown or capital efficiency claim.
- Research only; no broker access, live orders, capital allocation or position sizing.

## Decision

Freeze this baseline for comparison. Do not tune E04 thresholds against the same 2025/2026 periods. Move to a new, distinct hypothesis family or collect better point-in-time breadth/index data before revisiting.
