# News intraday: relevance audit proxy and matched no-news controls

Date: 2026-12-04  
Branch: `experiment/news-intraday-feasibility`  
Input: read-only Finam probe artifact from workflow run [47307930791](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47307930791).

## Executive decision

The one-week sample still does not show a usable news-trading edge. A title-keyword relevance proxy identifies a small group of clearly company-named headlines, but those events show negative average raw LONG returns. A simple same-instrument, same-clock-time no-news control does not reveal a consistent positive event premium either.

This is a screening diagnostic, not a validated strategy test. Do not promote to trading or live signals.

## 1. Headline relevance proxy

The 124 symbol-linked event/instrument observations were assigned a transparent title-only heuristic:

- `direct_title_mention`: title contains a company-name alias (50 observations).
- `broad_or_sector_title`: title contains broad market/sector/investor language but not the company alias (46).
- `tag_only_no_title_mention`: symbol was linked by the feed, but the title does not mention the company or broad market/sector terms (28).

These are not human labels and do not assess whether the full article is truly relevant. The heuristic can miss ticker-only references and can misclassify sector stories. It is intended to expose the feed's noisy symbol association, not to serve as a production classifier.

## 2. Raw LONG response by heuristic group

Mean return from first M5 candle after publication, entry at that candle's open:

| Heuristic group | N at 5m | 5m mean | 15m mean | 30m mean | 60m mean |
|---|---:|---:|---:|---:|---:|
| Direct company-name mention | 50 | -0.0447% | -0.0350% | -0.0683% | -0.0616% |
| Broad/sector headline | 46 | -0.0005% | +0.0095% | -0.0065% | -0.0977% |
| Feed-tag only / no title mention | 28 | -0.0376% | -0.0092% | +0.0470% | +0.0711% |

The positive 60-minute mean in the feed-tag-only group is not evidence of an edge: it is a weak relevance group, only 28 observations, and it has not been human-audited or held out. The directly named group is negative on average at every horizon.

## 3. Matched no-news control

For each event, candidate control bars were selected from other calendar dates for the same instrument, within ±10 minutes of the event's M5 clock time, excluding bars with any symbol-linked news within ±60 minutes. Up to three nearest-date controls were averaged per event. Event-minus-control is computed per event and then averaged.

| Horizon | Event mean | Control mean | Paired event-minus-control mean | Paired N |
|---|---:|---:|---:|---:|
| 5m | -0.0267% | -0.0175% | -0.0093% | 118 |
| 15m | -0.0127% | -0.0123% | +0.0055% | 118 |
| 30m | -0.0193% | -0.0023% | -0.0129% | 118 |
| 60m | -0.0405% | -0.0340% | -0.0287% | 109 |

This rough control suggests that the average event response is not materially better than ordinary same-clock-time movement. The 15-minute paired difference is slightly positive, but the effect is tiny, unstable and not net of costs.

### Important limitations of the control

- Only one week of data is available; same-clock-time controls are drawn from a small number of other dates.
- Controls are not matched on weekday, volatility, market trend, liquidity or sector conditions.
- Controls can be reused across events, and events can overlap; observations are not independent.
- Feed-linked news is incomplete as a measure of all information arriving in the market.
- No bid/ask spread, slippage, commissions, queue position or executable fill model is included.
- Historical `received_at` is not live receipt time; a historical event study cannot prove real-time availability.

## 4. What the data says now

1. The raw symbol-news association is noisy: 28/124 linked observations have no company-name mention in the headline, and many broad headlines mention several unrelated instruments.
2. The company-name title subset does not show a positive raw LONG response.
3. The rough no-news control shows no reliable positive event premium.
4. Negative returns do not automatically create a SHORT strategy. A SHORT rule needs a frozen directional classifier and a separate cost-aware test.
5. The sample is too short to conclude that news trading is impossible; it is enough to reject the naive rule “buy every symbol-linked news item”.

## 5. Next research gate

- Manually audit the full 124-event table (title, excerpt, symbol tags, publication time and returns) and mark relevance, news type, novelty and directional interpretation before looking at outcomes where practical.
- Expand to at least 8–12 weeks of timestamped history, preserving versions and corrections.
- Collect live subscription events in shadow mode and record local receive timestamps.
- Build a stronger matched control across multiple weeks, matching clock time, weekday, volatility and broad-market regime.
- Freeze a rule before measuring it; report LONG and SHORT separately, with realistic cost sensitivity and chronological holdout.
- Keep the scalper experiment separate; this study does not test a scalping strategy.

Research only. No account, order, position or broker execution endpoint was called.
