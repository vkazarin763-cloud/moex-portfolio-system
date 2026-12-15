# Robert Carver / MOEX: isolated research

Status: research design only. No production integration, no scheduled execution, no Telegram delivery, and no broker access.

## Research objective

Evaluate whether systematic futures methods documented by Robert Carver can be adapted to a small, liquid MOEX futures universe. The work is experimental. It must not be presented as a profitable strategy before out-of-sample and shadow results support that conclusion.

## Author and source verification

- Robert Carver's professional background is documented by Queen Mary University of London and the publisher: derivatives trading at Barclays, portfolio management at AHL, and responsibility for a multi-billion-dollar fixed-income portfolio.
- Carver states on his own biography page that he trades and invests his own money using methods described in his books.
- Primary futures strategy source: *Advanced Futures Trading Strategies* (2023), which describes 30 futures strategies, their rules, historical behaviour, and risk.
- Supporting system-design source: *Systematic Trading* (2015), for system construction, forecast scaling, position sizing, and portfolio risk.
- Public implementation reference: https://github.com/pst-group/pysystemtrade

## Licensing boundary

The public `pysystemtrade` repository declares GNU GPL-3.0 (not Apache-2.0). Do not copy, vendor, or adapt its source files into this repository unless the project owner explicitly chooses to accept the applicable GPL obligations after reviewing them. This research will use independently written code based on published concepts and documented rules, with attribution; it will not reproduce book text or proprietary material. Recheck the upstream license before any code reuse.

## Separation requirements

- Keep this research under its own package, report, and virtual ledger.
- Do not modify existing scanners, signal scoring, existing virtual-trade ledgers, Telegram routes, secrets, or Cron-job.org configuration.
- No live orders, no broker account access, no automatic execution.
- No new scheduled workflow until a validated research runner and data policy exist.
- Any eventual runner must be manually invoked or explicitly approved as a separate shadow process.

## Candidate methodology

The futures book covers multiple distinct families, including trend following, carry, breakouts, fast mean reversion, cross-instrument spreads, and calendar strategies. Do not treat all 30 strategies as one system. Select a small number for independent evaluation and record the exact rule version and source for each.

Use *Systematic Trading* as the supporting framework for:
1. Trend / carry forecast construction and scaling, where applicable to the selected strategy.
2. Volatility estimation and risk-based position sizing.
3. Portfolio-level diversification and exposure constraints.
4. Turnover, commissions, spread, slippage, and roll costs.
5. Robustness across parameters and market regimes.

Do not mix Carver methods with the previously discussed Clenow breakout model. Clenow and Carver are separate research tracks and must have separate names, ledgers, and results.

## MOEX data and contract controls

- Start with a small universe selected from current MOEX futures metadata using observed liquidity, turnover, and open interest; never hardcode a guessed list as "most liquid".
- Resolve each exact contract series from exchange/provider metadata.
- Persist contract multiplier / point value, tick size, price step, expiry, settlement details, and currency. Missing or contradictory contract metadata means the contract is excluded.
- Model expiries and rolls explicitly. Never stitch raw contract prices without a documented adjustment method.
- Keep raw contract candles separate from any derived continuous series.
- Validate candle timestamps, duplicates, gaps, zero-volume bars, stale data, and session boundaries.
- Record data provider, retrieval time, source timestamp, and coverage for every dataset.

## Data availability gate

The current repository's Finam adapter documents a maximum of 365 days for daily bars and 30 days for hourly bars. That is sufficient only for a preliminary implementation check, not a convincing long-horizon validation.

MOEX ISS exposes futures candles and candle-availability borders. In a live read-only check on 2026-12-14, the public futures securities/marketdata endpoint and daily candle endpoints returned data without an authenticated session. This confirms access for the tested requests only; it does not guarantee every ISS product or real-time feed is free. Before a performance backtest, query the exact eligible contracts and intervals, record actual available date ranges, and confirm coverage again. Do not silently substitute synthetic or incomplete history.

If only one year is available, label results "preliminary", do not claim long-term edge, and continue a separate forward shadow test while accumulating observations.

### Expiry and roll audit (no continuous series yet)

The new `research/carver_moex/roll_audit.py` compares adjacent expiries only when their expiry dates are supplied explicitly and verified against MOEX contract specifications or an official calendar. It does not derive expiry dates from the ticker suffix.

For each adjacent pair it reports:
- actual overlapping candle sessions and the available-range gap;
- the first date on which the incoming contract's volume exceeds the outgoing contract's volume for the configured number of consecutive overlapping sessions;
- an expiry-buffer fallback date (calendar days, clearly marked as a fallback);
- same-day close-price difference when both contracts have a bar on the proposed roll date.

Example input shape:

```json
{
  "contracts": [
    {"secid": "SiH6", "expiry_date": "2026-03-19"},
    {"secid": "SiM6", "expiry_date": "2026-06-18"}
  ],
  "daily_bars": {
    "SiH6": [{"begin": "2026-03-10", "close": 90, "volume": 120}],
    "SiM6": [{"begin": "2026-03-10", "close": 95, "volume": 90}]
  }
}
```

Run with `python -m research.carver_moex.roll_audit --input verified-roll-input.json`. These dates above are illustrative test data, not a MOEX calendar. The tool proposes roll dates for review; it does not splice contracts or back-adjust prices.

**Data access caveat:** the official MOEX ISS developer manual states that historical data in the `/iss/history` namespace (except indices) is subscriber-only, while delayed current market data and general instrument specifications are available without authentication. Before a bulk historical pull, verify which exact candle endpoint is being used and whether it returns the required depth for the account. Do not silently substitute a short current-chart history for expired-contract history.

### First live adjacent-expiry check: SiZ6 → SiH7 (2026-12-14)

A read-only check fetched daily candles directly from the public ISS candle endpoints for both exact SECIDs over 2026-10-01 through 2026-12-14. Both returned the same 52 observed daily sessions, with no missing overlap dates in this requested window. The official SiH7 contract page lists SiZ6 expiry/last trading day as 2026-12-17 and SiH7 as 2027-03-18. SiH7 contract parameters shown by MOEX are lot size 1,000, price tick 1 RUB per lot, tick value 1 RUB, cash settlement.

Observed volume comparison: SiH7 volume did not exceed SiZ6 volume for two consecutive overlapping sessions at any point in the supplied window. Therefore no volume-crossover roll date was confirmed. The five-calendar-day expiry fallback threshold is 2026-12-12 (Saturday); the audit now snaps that threshold back to the latest supplied overlapping trading session, 2026-12-11, rather than proposing a weekend date. On 2026-12-11 the closes were 83,108 (SiZ6) and 84,180 (SiH7), a raw calendar-spread difference of +1,072 points (+1.29% versus SiZ6). This is not a realized roll cost or P/L: it is only the same-day price difference between two separate contracts.

This is a successful proof that public daily candles for these active expiries can be read and compared. It does not prove that expired-contract histories are available indefinitely, nor that the series are complete over their full lifetimes. The live sample does not yet justify a continuous series or a strategy backtest. The roll fallback was also hardened so it chooses an observed overlapping session when the calendar-day threshold falls on a non-trading day.

A second, retrospective check used a genuinely expired adjacent pair, SiZ5 → SiH6. MOEX's official contract pages list SiZ5 last trading day/expiry as 2025-12-18 and SiH6 as 2026-03-19. Public ISS candle requests returned both contracts' daily bars over 2025-10-01 through 2025-12-18, including the expired SiZ5 contract. In the final nine supplied overlapping sessions (2025-12-08 through 2025-12-18), SiH6 volume exceeded SiZ5 only on 2025-12-18, the outgoing contract's last trading day; it did not satisfy the two-consecutive-session crossover rule before expiry. The five-calendar-day fallback threshold was Saturday 2025-12-13, so the corrected audit selects Friday 2025-12-12, the latest observed overlapping session on or before that threshold. Closes that day: SiZ5 79,185 and SiH6 81,484, a raw difference of +2,299 points (+2.90% versus SiZ5). This spread is not a transaction cost or P/L. The result demonstrates that the tested public candle endpoint can return at least this expired contract's daily history; it does not establish unlimited historical depth for all contracts.

### Multi-expiry historical sample: four consecutive Si rolls

A second batch of read-only requests fetched daily OHLCV for four adjacent pairs around their official MOEX expiry dates. Each SECID and expiry date below was checked against its individual MOEX contract page; both contracts in each pair returned the same observed trading dates in the sampled window.

| Outgoing → incoming | Official outgoing last trade / expiry | Shared daily sessions fetched | Incoming volume > outgoing for 2 consecutive sessions? | Audit decision |
|---|---:|---:|---|---|
| SiH5 → SiM5 | 2025-03-20 | 9 | No; only on expiry day | Fallback: 2025-03-14 |
| SiM5 → SiU5 | 2025-06-19 | 8 | No; only on expiry day | Fallback: 2025-06-13 |
| SiU5 → SiZ5 | 2025-09-18 | 9 | Yes, beginning 2025-09-17 | Volume crossover: 2025-09-17 |
| SiZ5 → SiH6 | 2025-12-18 | 9 | No; only on expiry day | Fallback: 2025-12-12 |

On the selected date, the incoming-minus-outgoing close differences were respectively +4,155 points (+4.85%), +3,803 (+4.83%), +3,451 (+4.15%), and +2,299 (+2.90%). These are raw calendar-spread differences between two distinct contracts, not actual execution costs, returns, or P/L. The fallback dates are the latest observed overlapping sessions on or before the expiry-minus-five-calendar-days threshold; they land on trading sessions rather than weekends.

This sample confirms that the public ISS candle endpoint returned the tested historical expired contracts SiH5, SiM5, SiU5, and SiZ5, not only active contracts. It also shows why the volume-crossover rule must have a fallback: three of four pairs did not meet the two-session confirmation before expiry. Four quarterly transitions are still a small sample. Do not treat this as proof of a universal roll rule, full-depth availability, or a validated continuous-futures construction.

Official MOEX contract pages used for expiry verification:
- [SiH5](https://www.moex.com/en/derivatives/futures-on-currency/sih5), [SiM5](https://www.moex.com/en/derivatives/futures-on-currency/sim5)
- [SiU5](https://www.moex.com/en/derivatives/futures-on-currency/siu5), [SiZ5](https://www.moex.com/en/derivatives/futures-on-currency/siz5)
- [SiH6](https://www.moex.com/en/derivatives/futures-on-currency/sih6)

### Combined research data pipeline

The isolated runner `research/carver_moex/research_pipeline.py` now connects the live universe selector to the daily history audit. It selects the current liquid contracts, fetches the requested candle range for each, and writes one combined JSON report.

Manual invocation during an active MOEX futures session:

```bash
python -m research.carver_moex.research_pipeline --from-date 2023-01-01 --till-date 2026-12-14 --limit 12 --output carver-moex-research-data.json
```

Outside an active session, strict quote-freshness filtering may intentionally return an empty universe. This is not a reason to reuse stale quotes or silently substitute a saved list. The report explicitly warns that a current expiry is not a continuous futures history. Historical Carver backtests must wait until expired-contract chaining, roll dates, adjustment methodology, and contract specifications have been validated.

### Daily history quality audit

A second read-only utility, `research/carver_moex/history_audit.py`, now downloads actual daily OHLCV candles from MOEX ISS with offset pagination and reports:

- received rows and first/last candle dates;
- duplicate dates and whether rows arrived chronologically;
- missing required OHLCV fields, non-positive closes, zero-volume rows, and invalid OHLC relationships;
- long calendar gaps for manual review.

Run it for the currently selected contracts (or a small hand-picked sample) with an explicit date range:

```bash
python -m research.carver_moex.history_audit --tickers SiZ6 GDZ6 IMOEXF --from-date 2024-01-01 --till-date 2026-12-14
```

The audit deliberately does not label weekends or exchange holidays as missing sessions. A >4-calendar-day gap is only a review flag until an authoritative trading calendar is applied. It also does not build continuous futures, adjust rolls, or calculate strategy returns. The first research pass should use the contracts with the longest verified coverage and publish data-quality results before any strategy backtest.

### Dynamic universe selector implementation

A read-only selector is now implemented at `research/carver_moex/universe_selector.py`. It requests the official FORTS securities and marketdata blocks in one call, then:

- excludes crypto-labelled underlyings;
- rejects missing/non-positive last price, insufficient trade count, zero volume/turnover, and quotes older than the configured freshness limit;
- groups expiring series by underlying and retains the most active expiry, avoiding duplicate exposure to the same underlying;
- ranks by session turnover (`VALTODAY`) and then trade count;
- defaults to at most 12 underlying families, a minimum of 100 trades, and a 20-minute quote-age limit; all are configurable from the CLI.

Run manually with:

```bash
python -m research.carver_moex.universe_selector --limit 12 --min-trades 100 --max-quote-age-minutes 20
```

The selector preserves the exact case of MOEX `SECID` values because some identifiers are mixed-case. It is not connected to production scanners, Telegram, Cron-job.org, or any scheduled workflow. Its output is a research candidate universe only; contract specs and full candle continuity still need separate validation.

### Live ISS probe snapshot (2026-12-14)

The public endpoint `/iss/engines/futures/markets/forts/securities.json` returned both contract metadata and current marketdata. The marketdata block supports a compact activity ranking using `LAST`, `NUMTRADES`, `VOLTODAY`, `VALTODAY`, `OPENPOSITION`, and `UPDATETIME`. A snapshot sorted by `VALTODAY` showed the following high-turnover contracts (turnover is the ISS `VALTODAY` field; values below are raw RUB amounts as returned by ISS):

| Contract | Trades | Volume | Turnover | Open interest |
|---|---:|---:|---:|---:|
| SiZ6 | 198,561 | 1,169,333 | 96.10 bn | 3,886,828 |
| GDZ6 | 72,547 | 224,204 | 68.63 bn | 456,812 |
| CRZ6 | 162,233 | 5,603,399 | 66.27 bn | 20,150,246 |
| MXZ6 | 76,547 | 227,832 | 50.81 bn | 236,462 |
| NGZ6 | 103,463 | 1,414,987 | 45.61 bn | 338,878 |
| IMOEXF | 57,094 | 1,310,359 | 29.25 bn | 2,065,962 |
| CNYRUBF | 38,029 | 1,929,509 | 23.92 bn | 15,244,838 |
| USDRUBF | 23,933 | 259,375 | 21.61 bn | 881,776 |
| BRF7 | 52,928 | 334,467 | 21.26 bn | 653,236 |
| SVZ6 | 74,527 | 579,976 | 20.54 bn | 515,908 |

This is one session snapshot, not a permanent ranking. Exclude crypto-linked contracts from the research universe and avoid counting multiple expiries of the same underlying as separate independent markets. The live universe selector must re-rank every run and reject zero-volume, zero-turnover, missing-price, or stale quotes.

Daily candle borders (interval 24) and actual daily candles were checked for seven contracts. All seven returned ten daily candles for 2026-12-01 through 2026-12-14 (ten trading sessions):

| Contract | First available daily candle | Last available daily candle |
|---|---|---|
| SiZ6 | 2024-12-17 | 2026-12-14 |
| GDZ6 | 2025-12-15 | 2026-12-14 |
| CRZ6 | 2025-06-17 | 2026-12-14 |
| MXZ6 | 2025-09-19 | 2026-12-14 |
| NGZ6 | 2026-05-20 | 2026-12-14 |
| IMOEXF | 2023-11-14 | 2026-12-14 |
| CNYRUBF | 2022-12-05 | 2026-12-14 |

The date borders are coverage bounds, not a guarantee of uninterrupted bars. The sampled candle request confirmed recent OHLCV rows, but a full-history gap/duplicate/zero-volume audit is still required. Coverage ranges from roughly seven months to four years, far short of the 50+ year history used in the book's examples. This is enough to validate the data pipeline and run cautious preliminary tests, not to claim that a Carver strategy has been robustly validated on MOEX.

## Validation protocol

1. Verify source rules and translate them into a written, versioned specification.
2. Build deterministic unit tests with hand-calculated examples.
3. Validate contract metadata and candle coverage before strategy calculations.
4. Use chronological in-sample / validation / untouched out-of-sample periods; no random shuffling.
5. Include realistic fees, bid/ask spread, slippage, contract multipliers, roll effects, and rejected/missing data.
6. Report net return, annualized volatility, maximum drawdown, Sharpe/Sortino where meaningful, turnover, exposure, trade count, and per-contract contribution.
7. Run parameter sensitivity and regime splits; disclose weak periods and concentration.
8. Only after the historical gates pass, start an isolated virtual ledger. No real-money trading.

## Initial acceptance criteria

- No changes to existing production paths.
- No trade can be opened from future, stale, or missing data.
- Every simulated P/L uses verified contract point value and costs.
- Every roll is explicit and auditable.
- Reports distinguish gross and net results and identify data limitations.
- A strategy is not promoted based on a single favorable period or a small number of trades.
