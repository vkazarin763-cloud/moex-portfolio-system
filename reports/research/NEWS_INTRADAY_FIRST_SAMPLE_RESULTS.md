# MOEX intraday news probe — first sample results

Date: 2026-12-04  
Branch: `experiment/news-intraday-feasibility`  
Scope: read-only historical news and SBER@MISX M1/M5 bars. No account, order, position, or execution endpoints were called.

## 1. What the artifact actually contains

The successful workflow artifact was downloaded and inspected.

- Requested news interval: 2026-11-04 09:18:57Z through 2026-12-04 09:18:57Z.
- News pages fetched: 50, exactly 100 items per page; 5,000 records total.
- The API response still contained `next_cursor` after page 50. Therefore this is a capped sample, not the complete month.
- Earliest publication in the retrieved sample: 2026-11-18 13:32:00Z; latest: 2026-12-04 09:02:00Z.
- Unique source/id/version tuples: 5,000; records missing `published_at`: 0.
- Sources: Finam 1,551; Depositary 3,102; Events 347.
- Records with linked symbols: 1,089.
- SBER@MISX appears in linked symbols on 23 records. A linked-symbol tag is not proof that the headline is specifically about SBER; at least one linked record is clearly about PhosAgro, illustrating this limitation.

## 2. Price data quality

| Series | Rows | Coverage | Duplicate timestamps | Invalid OHLC |
|---|---:|---|---:|---:|
| M1 | 5,040 | 2026-11-27 09:19Z – 2026-12-04 09:18Z | 0 | 0 |
| M5 | 5,040 | 2026-11-04 09:20Z – 2026-12-04 09:15Z | 0 | 0 |

No M1/M5 row was marked as a data snapshot. The M5 series includes weekend sessions. These should not be automatically discarded: MOEX's 2026 schedule provides additional weekend trading sessions, generally 09:50–19:00 Moscow time, with specific weekends excluded. The sampled weekend dates (Nov 7–8, 14–15, 21–22) are consistent with that schedule. See MOEX: https://www.moex.com/n95564 and the later 2026 calendar update: https://www.moex.com/media/files/news/kratkij-torg-kalendar.pdf

The bars are technically clean by duplicate/OHLC checks, but this does not independently prove every bar is an executable trade or validate the API's candle timestamp convention.

## 3. Preliminary SBER event-window calculation

Method:
- Select the 23 records whose linked-symbol list contains `SBER@MISX`.
- For each publication, use the first M5 bar whose timestamp is strictly later than `published_at`; use that bar's open as the notional entry.
- Measure close-to-entry-open price change after 1, 3, 6, and 12 M5 bars (5/15/30/60 minutes), requiring the exit bar to remain on the same calendar date.
- This is a raw LONG-side price-response diagnostic, not a LONG/SHORT strategy. No sentiment classifier, trade filter, spread, slippage, commissions, or fill model is included.

| Horizon | Events | Mean return | Median return | Mean absolute move |
|---|---:|---:|---:|---:|
| 5 min | 23 | +0.0132% | +0.0035% | 0.0451% |
| 15 min | 23 | +0.0119% | +0.0071% | 0.0845% |
| 30 min | 22 | -0.0099% | -0.0403% | 0.1367% |
| 60 min | 21 | -0.1088% | -0.0035% | 0.2474% |

The 60-minute mean is strongly affected by one approximately -1.73% event-window return; its median is near zero. The 30- and 60-minute windows have fewer observations because the required same-day future bars were not available at the sample boundary.

For scale only, a hypothetical 10 bp round-trip cost would exceed the mean raw directional return at every horizon. Subtracting 10 bp from the mean produces approximately -0.0868%, -0.0881%, -0.1099%, and -0.2088% at 5/15/30/60 minutes respectively. This is a sensitivity illustration, not a measured SBER execution cost.

## 4. Interpretation / decision

This sample does **not** establish a tradable news edge.

Reasons:
1. Only 23 SBER-linked records, clustered on 12 dates; several are broad market/sector commentary rather than direct SBER catalysts.
2. Symbol linking is too permissive to use as the sole relevance filter.
3. The 5,000-record page cap left a cursor, so the requested 30-day history was not fully collected.
4. Historical `received_at` is response-formation time, not the original live receipt time. The event study therefore uses source `published_at`; it cannot prove when a live bot could first have acted.
5. The calculations are gross price diagnostics, not executable backtests. No sentiment labels or actual spread/slippage data are available here.

## 5. Next research gate

- Increase pagination in controlled batches or narrow the history window to obtain complete coverage and record all cursors.
- Broaden M5 collection to a defined set of liquid MOEX stocks, matching each instrument only to relevant news.
- Store live `SubscribeNews` receipt timestamps locally in a shadow collector, preserving corrections/deletions and source versions.
- Manually audit a sample of relevance and sentiment labels before evaluating any automated classifier.
- Compare event windows with matched non-news control windows and separate LONG/SHORT outcomes; report gross and cost-sensitivity results.
- Keep the scalper track separate: it needs reliable M1/tick/order-book data and a realistic execution model.

**Status: feasibility probe succeeded; first SBER sample is insufficient and does not justify a trading bot or live signals. Research only.**
