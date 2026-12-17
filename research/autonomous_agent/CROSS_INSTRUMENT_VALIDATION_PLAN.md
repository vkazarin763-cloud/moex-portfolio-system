# Cross-instrument validation plan

Status: MIX validation runner implemented on the research branch; the next manual workflow run must execute its tests and generate the first MIX P/L report. No MIX profitability result is established yet.

## Objective

Test whether the strongest pre-registered Si candidates generalize to other liquid MOEX futures. The purpose is instrument-level replication, not to find a fresh best-performing instrument and crown it from the same sample.

Initial candidates, frozen from the Si screen:
- `sma_slope_20`
- `price_sma_50`
- `macd_12_26`
- `trend_20` as a simple baseline
- `vol_scaled_mom_20` as a lower-drawdown comparator

Do not retune parameters per instrument. The same signal definitions and chronological splits must be used for every instrument.

## Instrument eligibility

An instrument may enter the experiment only after its official MOEX contract specifications and history are independently checked. The manifest must include:
- exact security ID for every expiry and official expiry/last-trading date, with source URL and retrieval date;
- quote currency and price quotation convention;
- contract multiplier / lot size;
- minimum price step and tick value in RUB;
- point value and settlement convention;
- official trading-session calendar or an explicit limitation;
- volume and open-interest availability, with zero/missing values preserved;
- broker commission schedule and its calculation basis, or a clearly labelled conservative proxy;
- initial and maintenance margin history if available, otherwise account feasibility remains unknown.

Never infer expiries from ticker suffixes. Never copy Si's tick value, multiplier, price scale, or commission formula to another contract.

## Data and roll rules

1. Fetch exact contract candles from MOEX ISS, preserving raw OHLCV and source metadata.
2. Audit duplicates, missing fields, non-positive prices, invalid OHLC, zero-volume rows, date gaps, and overlapping adjacent expiries.
3. Require explicit, sourced expiry metadata for every adjacent contract pair.
4. Determine roll dates only from an audited, predeclared rule. Preserve the chosen rule and all candidate dates.
5. Calculate signal features on a causal adjusted series, but calculate P/L on the actual held contract. Do not earn P/L across the price gap between expiries.
6. Include both legs and modeled costs at rolls. If the required overlap or metadata is absent, mark the instrument ineligible rather than fabricate a continuous series.

## Frozen experiment design

- Use the existing five frozen candidates above; no new parameter search.
- Use the same calendar boundaries across eligible instruments where histories permit.
- Reserve a final chronological holdout that has not been used to choose candidates. Previously inspected Si periods are not a fresh holdout.
- Report per-instrument results first, then an equal-risk portfolio only if sizing and contract risk can be defensibly normalized.
- Include 0.5, 1, 2 and 4 tick-per-side cost scenarios as execution proxies unless observed spread data exists.
- Report gross P/L, commission, spread/slippage proxy, roll costs, net P/L, turnover, active exposure, drawdown, worst segment, trade count, and top 1/3/5 trade contribution.
- Run leave-one-instrument-out analysis and block/bootstrap uncertainty intervals. Do not treat daily observations as independent.
- Compare with flat/cash and a simple trend baseline on identical dates and costs.
- Apply a multiple-testing-aware interpretation. Instrument selection itself is another source of selection bias.

## Capital translation

The reference capital is 50,000 RUB, but per-contract P/L divided by 50,000 is only an illustration, not an account return. Do not claim a contract is affordable unless the relevant broker's margin requirement and a predeclared reserve are known. Report:
- exchange initial/maintenance margin and source date;
- broker margin if available;
- worst historical adverse move / drawdown per contract;
- margin plus drawdown plus reserve versus 50,000 RUB.

If margin or reserve is unknown, output `account_feasibility: unknown`. Do not assume fractional contracts, leverage, compounding, or a fixed margin.

## Promotion gates

A candidate remains research-only unless it:
- is positive net of costs on more than one eligible instrument;
- is not dependent on one exceptional trade or one expiry;
- survives the 2-tick and 4-tick stress cases;
- has acceptable drawdown and turnover on the same risk basis;
- beats or diversifies the baseline on the untouched holdout;
- has adequate sample size and uncertainty bounds that do not make the result indistinguishable from noise.

A positive pooled result cannot hide a losing instrument. Show every instrument separately. If data quality, metadata, or independent sample is inadequate, label the result `inconclusive`.

## Safety boundary

Research only. No broker connection, account access, orders, live signals, production scanner changes, Telegram changes, scheduled automation, paid data, or paid model/API usage. No automatic PR merge. The cross-instrument runner must fail closed on missing contract metadata.


## MIX runner implementation status (2026-12-17)

The branch now contains `research/autonomous_agent/mix_cross_validation.py` and focused tests. The manual research workflow runs the MIX runner after audited MIX history acquisition and uploads `mix-cross-instrument-validation.json`.

- Frozen candidates: sma_slope_20, price_sma_50, macd_12_26, trend_20, vol_scaled_mom_20.
- Roll buffer sensitivity: 5, 7 and 10 calendar days.
- Execution-cost proxies: 0.5, 1, 2 and 4 ticks per side.
- MIX tick value: 25 RUB for a 25-point tick, implying 1 RUB per index point for the current published contract specification.
- Finam published futures commission proxy: 0.08% on sells, 0% on buys.
- Historical exchange fees are not included; the published Finam tariff says exchange fees are charged additionally.
- Historical margin and broker reserve are unknown. The 50,000 RUB return translation is illustrative only.
- Runner output is still research-only and awaits execution in GitHub Actions. A successful test run is not evidence of profitability.


## SBERF third-instrument extension (2026-12-17)

A third instrument pipeline has been added for Sberbank ordinary-share futures (MOEX short codes SRH4 through SRH7). The official MOEX Sberbank futures contract page lists the quarterly contract calendar and identifies the contract as deliverable; the current SRZ6 specification lists 100 shares per contract, a 1-point price tick and a 1 RUB tick value. These are current references only and must be checked against each historical expiry before interpreting P/L.

- New acquisition module: `research/carver_moex/fetch_sberf_roll_history.py`.
- New frozen validation runner: `research/autonomous_agent/sberf_cross_validation.py`.
- Candidate set remains frozen from Si: sma_slope_20, price_sma_50, macd_12_26, trend_20, vol_scaled_mom_20.
- Roll buffers remain 5, 7 and 10 calendar days; cost proxies remain 0.5, 1, 2 and 4 ticks per side.
- The model closes positions before expiry and does not model physical delivery. SBRF futures are deliverable, so this is a material limitation.
- Finam commission remains a published proxy, exchange fees are omitted, and historical margin/reserve are unknown.
- The reference 50,000 RUB translation is not an account-return simulation or proof that one contract is affordable.
- The manual Actions workflow on `main` now fetches SBRF history, runs focused tests and generates `sberf-cross-instrument-validation.json`.

This is a third-instrument replication attempt, not an untouched holdout: all five candidates were selected using the earlier Si research. Results must be reported instrument-by-instrument and not pooled to conceal a failure.
