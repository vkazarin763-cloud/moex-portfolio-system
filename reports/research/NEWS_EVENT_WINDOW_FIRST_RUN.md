# First compact news event-window collection

**Run:** https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/47309916348  
**Artifact:** `finam-news-event-windows-47309916348`  
**Branch:** `experiment/news-intraday-feasibility`  
**Mode:** read-only; no broker/account/order endpoints.

## Collection result

- News interval: 1 day, 375 news records across 4 pages.
- Pagination completed; no remaining cursor.
- Strict selection produced 3 event windows, all tagged to VTBR@MISX.
- Only 3 compact M5 requests were made; no broad M1/M5 history was downloaded.
- Each event has the original news record/version and its own short candle window.
- The other seven symbols produced no events passing both the Finam-linked-symbol and explicit-title-mention filters in this interval. This is not evidence that they had no relevant news.

## Preliminary price response

Entry proxy: open of the first M5 bar whose timestamp is strictly later than `published_at`; returns measured from that open to the close after the stated number of bars.

| Event | 5m | 15m | 30m | 60m |
|---|---:|---:|---:|---:|
| VTБ additional share issue | 0.0000% | +0.4119% | +0.0806% | -0.1791% |
| Roundup mentioning VTБ and other issuers | -0.1167% | +0.3590% | +0.2872% | -0.0628% |
| VTБ one-day bond placement | -0.0452% | +0.0181% | +0.2710% | unavailable |

The third event's 60-minute window was not fully available in the returned bars. Do not impute it.

## Interpretation

This is a pipeline smoke test, not evidence of a tradable edge:
- Only three observations, all one issuer and one day.
- One headline is a market-events roundup and may not be a clean VTБ-specific catalyst even though VTБ is explicitly named.
- No LONG/SHORT classification, matched controls, spread, commissions, slippage or execution-latency model yet.
- Bar-open entry is only a proxy, not a confirmed executable fill.

The collector achieved the intended data-volume reduction. The next quality improvement should distinguish company-specific catalysts from roundup headlines, then keep accumulating daily event windows. Do not promote any strategy based on this sample.

## Scheduling caveat

The workflow file currently lives on the research branch. Push-triggered test runs work there; GitHub scheduled workflows are reliably activated from the repository's default branch. Do not merge this research workflow into `main` until the user explicitly approves that operational change. Manual or branch-push tests can continue on this branch.

## Safety

Read-only Finam authentication, news-history and bars endpoints only. No live trading or Telegram signal publication.
