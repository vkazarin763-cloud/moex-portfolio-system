# NEWS INTRADAY — 8-symbol first event-study results

Date: 2026-12-04  
Branch: `experiment/news-intraday-feasibility`  
Workflow run: [47307930791](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47307930791)  
Artifact: `finam-news-intraday-probe`, 2,308,193 bytes, SHA-256 `03d1a92d3fd481a0640bedce0059a48c4cb2e0bf56c48cf32b8bf0991902123c`.

## Decision

**No tradable news edge has been demonstrated. Do not promote this into a signal bot or live strategy.** The data pull is successful and materially broadens the sample, but the event count is still small, symbol links are noisy, and raw returns are before all execution costs.

## Data collected

Requested window: 2026-11-27 09:35:41Z through 2026-12-04 09:35:41Z.

- 2,084 news records across 21 pages; all 2,084 have publication timestamps; no further cursor remained.
- Sources: Finam 665, Depositary 1,280, Events 139.
- 453 records carry at least one linked symbol.
- The eight target symbols have M1 and M5 bars. M5: 1,010 bars per symbol, zero duplicate timestamps and zero invalid OHLC rows. M1 counts: SBER 5,040; GAZP 5,040; LKOH 5,033; ROSN 5,037; NVTK 5,027; GMKN 4,992; VTBR 5,037; MOEX 4,925; zero duplicate timestamps and zero invalid OHLC rows in each.
- The linked-symbol counts in the news stream are not the same as relevant headlines. For example, some GAZP/ROSN/GMKN tagged records concern other companies or broad-market commentary. Symbol tagging is therefore only a coarse association, not a relevance classifier.

## Event-study method

For each news item whose linked-symbol array includes a target symbol:
1. Use source `published_at` as the event time.
2. Select the first M5 candle whose timestamp is strictly later than publication.
3. Hypothetical entry is that candle's open.
4. Measure close-to-entry return after 1, 3, 6 and 12 subsequent M5 bars (approximately 5, 15, 30 and 60 minutes).
5. This is a raw LONG-direction diagnostic. It does not infer sentiment, filter relevant headlines, model bid/ask, spread, slippage, commissions, partial fills, market impact or short borrow.

Historical API `received_at` is the response-formation time, not the original live receipt time. This study cannot establish when a real-time bot could have acted. Future shadow collection must record local receipt time from the live news subscription and preserve corrections/deletions.

## Results by symbol

Mean and median are arithmetic event returns, not compounded strategy returns. The counts at 60 minutes are lower where the sample ends before the full horizon.

| Symbol | Events | 5m mean | 15m mean | 30m mean | 60m mean | 60m median |
|---|---:|---:|---:|---:|---:|---:|
| SBER | 9 | +0.0267% | +0.0104% | +0.0399% | +0.0023% | +0.0737% |
| GAZP | 25 | +0.0001% | +0.0875% | +0.0657% | +0.1154% | +0.0962% |
| LKOH | 13 | -0.0893% | -0.1372% | -0.2066% | -0.2013% | -0.1872% |
| ROSN | 16 | -0.0398% | +0.0583% | +0.0313% | -0.0938% | -0.0547% |
| NVTK | 5 | +0.0231% | +0.0872% | +0.0142% | +0.1382% | +0.0299% |
| GMKN | 5 | -0.0068% | -0.0034% | -0.0710% | -0.1075% | +0.0183% |
| VTBR | 26 | -0.0231% | -0.0690% | -0.0708% | -0.1446% | -0.0762% |
| MOEX | 14 | -0.0420% | -0.0281% | -0.0194% | +0.0171% | -0.1165% |

Pooled event-symbol observations (not independent: one story may be linked to several instruments): 124 observations at 5/15/30m and 113 at 60m.

| Horizon | N | Mean | Median | Mean absolute move | Positive observations |
|---|---:|---:|---:|---:|---:|
| 5m | 124 | -0.0267% | -0.0328% | 0.1233% | 37.9% |
| 15m | 124 | -0.0127% | -0.0449% | 0.1816% | 38.7% |
| 30m | 124 | -0.0193% | -0.0167% | 0.2346% | 46.8% |
| 60m | 113 | -0.0405% | -0.0353% | 0.3123% | 46.9% |

A hypothetical 10 bp round-trip cost would make the pooled mean approximately -0.1267%, -0.1127%, -0.1193% and -0.1405% at these horizons. 10 bp is a sensitivity assumption, not a measured cost estimate. This calculation is illustrative only; it is not a trade simulation.

## Interpretation and limitations

- The pooled raw LONG mean is negative at all four horizons. Individual symbols differ, but the apparent positive pockets are based on very small samples (e.g. NVTK n=5) and are not evidence of a stable edge.
- Many symbol-linked stories are not directly about the tagged company. A headline relevance and sentiment classifier must be evaluated separately, preferably with human-audited labels.
- Repeated stories linked to multiple symbols make pooled observations dependent; they must not be treated as 124 independent news shocks.
- The sample covers only one week and cannot support robust chronological out-of-sample validation.
- M5 bar timestamps and entry-at-open are a simplified proxy. No executable quote/transaction-price model is present.
- The result is not a valid LONG-vs-SHORT comparison. Negative raw returns do not automatically imply a profitable SHORT strategy.

## Next gate

1. Build a human-audited relevance/sentiment subset, separating company-specific, sector, macro and unrelated tagged news.
2. Add a matched no-news baseline for the same instruments, clock times and volatility regimes.
3. Start a live shadow collector for news subscription events, recording local receive time, publication time, versions, corrections and deletions.
4. Evaluate LONG and SHORT separately only after a reproducible direction/filter rule is frozen; report event counts, chronological folds and sensitivity to realistic costs.
5. Keep the scalper track separate. A credible scalper test still needs longer M1/tick/order-book history and execution-quality assumptions.

Research only. No account, order, position or broker execution endpoint was called.
