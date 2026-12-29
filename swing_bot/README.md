# MOEX Swing Bot — research pilot 1

Three independent paper sleeves using Portfolio **ideas**, never copying its shares,
entry prices, current P&L or real-account positions. Each starts at an illustrative
100,000 RUB. The archived Portfolio thesis is a watch list, not an accepted
medium-term or short-term trade. No broker account, API credential, order transport,
production workflow, database write, Telegram, or live execution path exists here.

## Fixed hypotheses before observation (not optimized)

| Model | Decision timeframe | Technical confirmation | Time limit |
|---|---|---|---|
| Intraday | completed M15 | 8-bar directional breakout, 4-bar relative strength, volume >= 1.3x prior average | same session; entry cutoff 40 min, exit 10 min before model close |
| Short swing | completed H1 | 12-bar breakout, 8-bar relative strength, volume >= 1.2x | fifth session inclusive |
| Medium swing | completed D1 | 20-bar breakout, 20-bar relative strength, volume >= 1.0x | fortieth session inclusive |

All use independently reviewed directional thesis and a fresh regime filter;
mixed/range allows either direction; up/down excludes the opposing side. A
synthetic ACTIVE thesis is required in simulation. WATCH cannot enter. 
Risk exits may shorten any horizon. Stops and targets are respectively 2/3 ATR
for intraday and short, 3/5 ATR for medium, calculated on prior completed
bars. Entry waits for a new quote after the decision, expires within 15 minutes
and same synthetic session, and rejects entry drift beyond half the modeled
risk distance. Conservative position caps: five positions, <=10% indicative
equity per entry, risk sizing budget <=0.5%, cash / synthetic short collateral
checks. Quotes use bid/ask and depth lots; partially filled exits remain due.
The simulator uses deliberately conservative illustrative costs of 30 bp on each
side; short borrow accrues ACT/365 at an illustrative 13% pa against preceding
ask. These are **not verified account terms**, cannot support a real order, and
do not establish the performance of the hypotheses. Borrow is an explicit
synthetic fixture only. At a missing session-end quote, there is no invented
exit: the position remains unresolved until a later observable price.
Corporate-action uncertainty blocks the corresponding quote; this prototype
does not account for an actual dividend or split. Synthetic stock/bond-proxy and cash references are calculated separately only from
contemporaneous beginning/end fixture marks; they are not actual indices.
no comparisons to the historical Portfolio return are calculated without a
common start and comparable data.

## Executable offline checks

Python 3.10+, standard library only. Run:

```bash
python -B -m unittest swing_bot.test_engine swing_bot.test_audit -v
python -B -m swing_bot demo --output /tmp/swing-demo.json
python -B -m swing_bot audit --archive /private/path/17883740438.zip
```

The demo is deliberately artificial: TESTL and TESTS, constant execution marks
after a signal interval, 40 synthetic sessions. It tests timing, costs, exits,
missing or late quotes, and separation across the three horizons. Its P&L is
mechanical and not a return estimate. Exact duplicate replay accepts the same
immutable journal; different contents are refused, atomic no-clobber creation.
The archive command accepts only the pinned existing verified artifact, publishes
aggregate counts, never imports personal balances, order IDs, raw entries, or
reports into the public branch. The current archived 41 theses (35 long / 6
short) all require independent review, so the real eligibility count is zero.

## Next gate, before market-driven virtual observation

1. Read-only import of latest successful Portfolio readiness, verify exact
   repository/workflow/commit/artifact digest, timestamp and ticker/ISIN.
   Reconcile archived identity and thesis, not portfolio quantities. Update
   universe by timestamp, no retroactive addition/deletion; stale thesis
   is WATCH, not ACTIVE. Record review source and original direction.
2. Finam quota/parser fix already queued for 29 December; use only the
   authorized bounded market-data reader after review. One shared cache:
   closed M15 bars then aggregate H1 only if all session chunks align,
   D1 official session close, independent quote-side timestamps. For
   intraday/H1 relative strength use matching price-index timestamps (not
   once-daily MCFTR); for comparisons use same-period MCFTR/RGBITR total
   return with distributions and costs documented. Respect instrument
   schedule, gaps, non-trading periods, freshness, actual bid/ask and
   volume/lot/depth semantics. No broad 41*3 reload on every cycle.
3. Market regime and news: verify current relevant sector/market snapshot and
   point-in-time news. Require evidence review separately from signal; don't
   turn the Portfolio's uncertain/watch-only positions into approved thesis.
   If a thesis remains WATCH, record candidate confirmations as observations
   only; no simulated market fill until its evidence is adequate.
4. Verify actual exchange costs, corporate actions (including short dividend
   compensation), collateral and borrow size/duration; fail closed. No more
   speculative quote admission. Build isolated persistent journal, daily and
   end-of-session reporting. For missed close record unresolved and resolution
   at the next actual valid quote, never fabricate a closing fill.
5. Ship a separate paper-only observation runner with a bounded 2-symbol
   market validation, then extend the watch universe as evidence permits.
   Freeze hypotheses and parameters before forward results. Compare three
   sleeves at identical dates/capital with original Portfolio same-start
   control, cash and cost-adjusted matched passive exposures. Require out-of-
   sample net evidence and drawdown review before any discussion of real
   trading. No live order path; user decides any securities orders.

This branch is standalone research code. Production Portfolio, its holdings,
VPS services, Supabase, Telegram schedules and all broker operations untouched.

### Offline audit contract

Synthetic steps use an exact countdown in whole minutes to a fixed close
within each session. A new session starts strictly after the preceding close.
M15/H1 must end in the current ordinal, D1 in the preceding ordinal.
Bar known_at covers the paired index too. These checks cannot authenticate
a real exchange calendar. Quote snapshots and benchmark endpoints must match
the replay clock exactly. Depth is a common conservative lot limit for both
sides. Synthetic borrow shares mean total capacity including outstanding
shares. A reduction below the position makes a full cover due, subject to
depth. Missing marks or unfinished exits freeze new risk. Borrow during gaps
uses the preceding ask, an estimate. Inspect reasons, unresolved and
drawdown_complete before interpreting any result. Use a new output path
for this revision. The CLI compares exact serialized bytes on repeat.

### Stage 2: offline WATCH source and bar observation boundary

`import-watch` imports only ticker, direction and capture time from a trusted
successful **main Portfolio readiness** linked-readiness archive. It requires a
separate verified GitHub receipt (repository, workflow ID, run/attempt, head SHA,
main, success, artifact ID/name, provider SHA-256 and creation timestamp). The
operator verifies the receipt from the authorized connector; supplied receipts
are not independently authenticated by this offline module. The exact ZIP bytes
are checked before parsing, duplicate JSON keys/members are refused, the virtual
book and open journal are reconciled, and only WATCH rows are retained. The CLI
prints aggregates; the immutable private cohort contains neither quantities nor
prices, broker/account details or original reasons. The capture time cannot be
before the artifact or source observation. The source older than 24 hours is
retained as a stale watchlist; **zero eligible entries**. No retrospective entries.

```bash
python -B -m swing_bot import-watch --archive readiness.zip --receipt receipt.json \
  --captured-at 2026-12-28T18:32:08Z --output private-watch.json
python -B -m swing_bot observe --cohort private-watch.json --packet private-bars.json
```

The synthetic observation packet uses schema `swing-bars/1` and an exact cohort hash.
Provide shared session ordinals and continuous trading intervals, fixed kopeck
prices/share volume and synchronized M15/H1/D1 bars. Expected full bars are
derived from the explicit calendar, without treating exchange breaks or partial
bars as full candles. Each equity and aligned reference value must have its own
availability timestamp at or before observation. The packet does not establish
external calendar, market-data or provider authenticity. Synthetic fixture
patterns are count-only; externally captured frames can report only structural
validity until an independently verified provider receipt, exchange calendar,
data timestamps and corporate-action mapping are implemented. The engine is
still synthetic-only; neither cohort nor input packet can promote an idea to
ACTIVE, produce fills, or access provider credentials or accounts.

`python -B -m unittest swing_bot.test_engine swing_bot.test_audit swing_bot.test_observe -v`
covers existing and new behavior. The verified historical readiness archive is
used only privately, never committed. Real data admission remains blocked
pending source freshness and independent validation of Finam limits, market
calendar, actual costs, borrowing and corporate actions.

### External structure check (offline, no trading)

```bash
python -B -m swing_bot observe --cohort private-watch.json --packet bars.json \
  --calendar calendar.json --capture-receipt capture.json --receipt-pin "$INDEPENDENT_SHA256"
```

Use a trusted private working directory. Obtain the lowercase receipt SHA-256
through an independent trusted channel before processing. Computing it from
the supplied bundle proves no origin. This tool has no trusted time service
or provider keys. It detects changes after pinning, cannot establish that
the original capture time was truthful and always reports unverified.

* `swing-capture/1` (8192 bytes max) binds exact file bytes via
  `cohort_sha256`, `bars_sha256`, `calendar_sha256`. Declare provider
  MOEX_ISS or FINAM, board TQBR, index IMOEX, calendar_source MOEX,
  and coverage mapping each candidate to supplied mode/count pairs
  (empty mapping for missing data). The synthetic constructor in
  `test_observe.capture` demonstrates the format only.
* `available_at` is the first instant the complete bundle was available
  to the observer, from WATCH capture through observation time inclusive.
  Both instrument and reference must have been available by then.
* `swing-calendar/1` contains sessions. External `swing-bars/2` omits
  calendar and source_receipt_sha256, adds index_unit=index_points_e4
  (10,000 units per point), index_start per bar, zero-based contiguous
  seq per window. Its cohort_sha256 remains the canonical object hash.
  External v1 is rejected. Synthetic v1 diagnostics do not authenticate inputs.

### Предварительная проверка 30.12.2026–10.01.2027 без API

```sh
python3 -B -m swing_bot calendar-preflight --date 2026-12-31
python3 -B -m swing_bot calendar-preflight --date 2027-01-07 --stock-response empty
python3 -B -m swing_bot calendar-preflight --date 2027-01-08 --stock-response outage
python3 -B -m swing_bot calendar-preflight --date 2027-01-10 --index RUSFARIND
```

Дата по Москве. stock-response — введённый оператором результат по акциям
(not_requested по умолчанию, empty, present или outage). Команда ничего
не скачивает. Код 0 означает сформированный отчёт. CLOSED означает ожидаемое
отсутствие торгов, UNKNOWN не разрешает вход. При сбое в закрытый день
stock_response отдельно сохраняет факт сбоя. Даты вне окна отклоняются.

* [MOEX](https://www.moex.com/n107479?nt=106) и [уточнение](https://www.moex.com/n106462?nt=111)
  дают закрытие 31 декабря — 3 января, обычные дни 4–6 и 8 января,
  дополнительные 7, 9 и 10 января. Для 30 декабря классификация акций
  в этом контракте отсутствует.
* [Финам](https://www.finam.ru/publications/item/grafik-raboty-finama-i-osobennosti-torgov-v-novogodnie-prazdniki-20261219-0900/)
  даёт общие рамки акций 06:50–23:50 и 09:50–19:00 соответственно.
  Фьючерсные 07:00 и окончание 23:50 7 января для акций неприменимы.
  Аукционы и непрерывные интервалы TQBR из этих рамок не выводятся.
* [Индексы](https://www.moex.com/n107090) не рассчитываются 31 декабря —
  3 января. RUSFARIND отсутствует весь проверяемый период. Отдельные
  индексы допсессий не заменяют IMOEX. Не заполнять пропуски нулями.
* [Finam](https://api.finam.ru/getting-started/chto-delat-kogda-api-otvechaet-ne-tak/svechi-i-torgovye-sessii/)
  формирует отдельные D1 по календарным дням. Внешний observe блокирует
  FINAM D1 до отдельной проверки соответствия сессиям. Перенос W на N
  из 3dd037f9 не применяется. 7→8 и 9/10→11 января остаются гипотезами.
  Для внешних окон, затрагивающих непроверенные праздничные интервалы,
  возвращается причина неопределённости даже при совпадении границ рядов.
  Время RFC3339 с зоной, максимум 6 знаков дробной секунды. Более точные
  метки требуют отдельного формата без потери точности.

### Следующий разрешённый сбор, пока не подключён

1. В частном каталоге зафиксировать свежий WATCH с независимой квитанцией
   и двумя заранее выбранными TQBR-бумагами. До запросов проверить квоту,
   права, ISIN и symbol. Для полной когорты в coverage и frames у остальных
   оставить пустые словари. Не изменять хеш когорты и не освежать старый снимок.
2. В каждый разрешённый день в 06:00 МСК сохранить Schedule по обеим бумагам
   на текущий и два следующих дня. Архива у Schedule нет. Сохранить исходные
   байты, источник, UTC времени получения, SHA256 и изменения. Сверить по
   официальным данным отдельные сегменты TQBR, метку торговой даты и точную
   серию/окна IMOEX. При пропуске этой сверки оставить UNKNOWN.
3. После подтверждения завершения интервала собирать по двум бумагам и
   эталону только закрытые окна. Требуются 12 M15, 24 H1, 42 D1. Исключить
   хвосты неполной длины и пересечение перерывов. Для D1 сохранить исходную
   календарную дату отдельно. Если нет 42 доказанных сессий, ждать накопления.
4. Фиксировать первые времена доступности отдельно для бумаги и индекса,
   ревизии хранить отдельно. Не датировать поздний ответ концом свечи.
   После получения последнего компонента закрепить available_at и внешнюю
   квитанцию swing-capture/1 по точным байтам, передать независимый pin
   команде observe выше. Текущий формат не подтверждает аутентичность
   поставщика и календаря. Даже структурно корректный результат остаётся WATCH.
