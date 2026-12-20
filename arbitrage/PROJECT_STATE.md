# MOEX ARBITRAGE BOT · контрольная точка 20.12.2026

Рабочая ветка feature/arbitrage-forward. База feature/arbitrage-bot@6d87e29. Код закреплён на 5c77541bc5fd73bc2dcb5c4491f198f24a926468. Ветка feature/arbitrage-schedule@38519e2f создана от main@e65a7e51 и отличается одним файлом .github/workflows/arbitrage-forward.yml. Объединение с main требует явного согласования. Не переносить всю исследовательскую ветку.

## Текущее состояние
- Реальная передача Finam → Actions → Supabase проверена в двух воскресных окнах. 0 строгих строк и сделок. Виртуальный вход и выход подтверждены только синтетически. Подтверждённых исполнимых пар нет. 215 тестов. Подробности и ссылки в TEST_RESULTS.md.
- Наблюдение готово к пилоту. Пятиминутные окна в 11:47, 15:47 и 18:47 мск по будням пока не активированы. Telegram только в виде текста. Реальные заявки отсутствуют.
- После разрешения перенести только workflow из feature/arbitrage-schedule. Проверить dispatch на main в активную сессию и первую автоматическую запись по run_id-attempt. Проверить возраст, перекос, долю awaiting_delta, thin и пропуски. Сравнить независимые календарные модели без оптимизации. Не повторять воскресную диагностику.
- До выводов об исполнении нужны доказательства единиц глубины, непрерывности обновлений, тарифов, фондирования, ГО и доступности неквалу. Диагностика прав счёта не подтверждает категорию. Задержка реакции двух ног и потери при одностороннем исполнении моделируются.
- Только добавление в отдельную moex_arb. Проба probe остаётся в БД. Удаление запрещено. Прочитать AGENTS.md и RUNBOOK.md.

## Архив исходной ветки
Приоритеты и команды ниже относятся к предыдущей ревизии. Реальные заявки, VPS и изменение других проектов вне задачи.

# MOEX ARBITRAGE BOT — состояние проекта
Обновлено: 2026-12-20, после успешного account-read diagnostic.

## Как продолжать
Репозиторий vkazarin763-cloud/moex-portfolio-system, ветка feature/arbitrage-bot.
Это отдельный проект «Арбитраж». Не изменять main, портфельный движок, другие ветки или чужие workflows. Все изменения ограничивать arbitrage/ и .github/workflows/arbitrage-*.yml.
Перед каждым этапом явно сообщать рекомендуемый режим GPT-6.2: Instant для диагностики, High для сложной архитектуры, экономить лимиты. Пользователь предпочитает максимум самостоятельной работы и прямые ссылки на конкретные Actions runs.
Цель: арбитраж на MOEX через Finam Trade API, потенциально отдельный реальный счёт и VPS после проверки, быстрый рост небольшого депозита без обещаний доходности. Инструменты для неквалифицированных инвесторов, доступность ещё не подтверждена. Только Finam для оперативных котировок, не MOEX ISS. Не расходовать AI Screener на потоковые данные. Не приобретать инфраструктуру до измеримых результатов.

## План: этап 6 из 8
1. Исследование стратегий — предварительно выполнено.
2. Отдельная ветка и CI — выполнено.
3. Расчётный движок — реализован и проверен тестами.
4. Рыночные данные — REST/WS подключены; качество синхронизации, единицы глубины и последовательность обновлений не подтверждены полностью.
5. Стратегии и адаптивный исследовательский отбор — реализованы базовые модели; прибыльность НЕ доказана.
6. Исполнение и риск — в работе. Симулятор, журнал и read-only Finam адаптер проверены; боевого исполнения нет.
7. Длительное наблюдение на текущем рынке — предстоит.
8. VPS — предстоит.

## Последнее подтверждённое состояние
192/192 unit tests passed: https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50653651129
Finam account/orders read diagnostic SUCCESS: https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50653655060
account_read=ok, orders_read=ok, account RTT 596ms, orders RTT 1133ms, schemas OK, margin/available_cash fields present. Snapshot not atomic, margin_verified=false, trade_enabled=false. Никаких сумм, идентификаторов или позиций счёта в журнале. Реальные заявки не отправлялись.
Latest code workflow commit 5439a9b14b32949cd4d4ed57e3c291b888906791.
Finam authentication uses existing GitHub secret FINAM_API_SECRET mapped to FINAM_SECRET in workflows. Never print secrets or raw account payloads.

## Карта модулей
- pricing.py: Decimal, matched LCM hedge units, two-leg executable bid/ask economics, fees/carry/reserve.
- market_data.py, finam_wire.py, finam_probe.py, stream_probe.py: reconstruct REST/WS book, normalize snake/camel, detect stale/skew, snapshot/partial updates; no verified sequence continuity or raw size unit semantics. Probe only.
- cash_carry.py, perpetual.py, calendar_spread.py, statistical.py, scanner.py: scenario models, gates, rolling prior-only mean/std. Assumptions are not verified profit.
- live_basis.py, rest_verify.py, confirmed_basis.py: strict source age<=2s/skew<=1s vs separate REST/WS consistent_only observations; consistency is not exchange freshness.
- fees.py, trade_spec_probe.py: charges, contract/lot specs; tariff and book depth units still unverified.
- paper_journal.py, live_paper.py, confirmed_replay.py: indicative paper and replay, no real fills.
- carry_scan.py, native_spread.py, perp_dated.py: broader economics research.
- intraday_research.py, expanded_research.py: forward futures experiments, 30/60/120s horizons, prior 10..30 observations, 2 std, model P&L after provisional fees/reserve, separate quality modes, unresolved positions never invent exits.
- adaptive_research.py: offline recompute from raw expanded artifacts; deduplicate exact blocks, reject overlap, no pooling modes or competing strategy P&L. Research eligibility only: >=3 trade days, >=30 closes, >=20 prior closes, >=5 latest day, positive net each trade day, no unresolved, closed-trade drawdown<=net. Thresholds experimental; no validated out-of-sample or market-regime model. All real trading disabled.
- execution_sim.py: PairLifecycle with matched integer lots, simulated intents, cumulative fill events, duplicate/invalid/unknown events, abort and bounded flatten recovery only after confirmed terminal previous batch. No broker connection.
- execution_guard.py: SQLite event journal, deterministic replay, stale writer fencing, restart blocks non-flat state, margin gate and advisory timeouts/kill switch. One position per DB. Risk gates not yet integrated with live adapter, no automatic reconciliation.
- finam_account_read.py: separate GET-only account/orders transport, strict identity, Decimal and portfolio parsing, anonymized diagnostic. Positions may include theoretical working orders; available cash may include credit; no atomic snapshot; no verified incremental margin. Order list is not proof of final state. No submit/cancel methods.

## Research results (not profit)
- Expanded market run 50646569472: 8/10 bases, 12 pairs, 18 futures, 70 consistent samples, 0 strict samples; 72 configurations. PLZL/NVTK no compatible pair via name heuristic. Artifact expanded-market-research ID 17374618504, retention 30 days.
- Adaptive run 50652123608: all 72 observe_only, no selection. Artifact adaptive-research 30 days. https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50652123608
- Intraday run 50641902199: 82 consistent and 15 strict sampled observations; no statistical opens/closes. Other live probes also no demonstrated profit.
- Dated carry scan 50639236162: 20 modeled pairs; 19 positive at zero financing, 14 at 10%, zero at 20/30%; best break-even ~12.52% annual stock-cash return, excluding margin/dividends etc. Not sufficient for deposit acceleration.
- Native calendar spreads 50640168849: 12 compared, zero positive raw gaps; possible shared liquidity.
- Perpetual/dated 50641241562: break-even 37–41 bps with provisional costs, no strict freshness.
- Provisional tariff from prior user settings: stock buy 0 sell 0.28%; futures buy 0 sell 0.08%; exchange/clearing, funding and actual tariff still need verification. No confirmed short permissions or nonqual eligibility.
- AI Screener shortlist SBER, GAZP, VTBR, LKOH, T, ROSN, SMLT, OZON, PLZL, NVTK frozen 2026-12-20; not automatic update. Last known weekly quota 69 used/81 remaining of 150, may change due to other projects. Check get_my_usage when needed; no calls on recent engineering steps.
- Artifacts per run expire (7 or 30 days), no permanent cross-run database or scheduled continuous collection. Need durable archive before expiry, no account-sensitive data in public repo.

## Next steps (recommend High for implementation, Instant for checking runs)
1. Read exact official Finam protobuf sources from FinamWeb/finam-trade-api commit 0570b88bed946d0f39246cd9a75c65e58de28bec, accounts/accounts_service.proto and orders/orders_service.proto (under proto/grpc/tradeapi/v1/). Need order identity/cumulative quantities, per-order GET, trade history, explicit distinction between active/terminal/unknown. Build reconciliation in simulator/read-only; never assume missing active order means cancelled, no blind retries. Client order ID max 20 chars; docs say order quantity in pieces, not lots; validate stock/futures conversions. Multi-leg enum exists but atomicity and support unverified. No actual order submission at this stage.
2. Verify own cash vs credit and broker per-instrument incremental margin/permissions; bind margin checks to intent planning and reconcile actual vs theoretical positions; handle disconnections/timeouts conservatively. Do not equate account available_cash with free margin.
3. Prepare long forward market observation on actual liquid trading sessions, archive non-sensitive raw market observations and independent model reports; don't optimize on tiny Sunday samples. Validate costs, depth units, eligibility and carry before qualifying strategy. No real-money launch until independently validated controls and data, no demonstrated profit yet.
4. Continue isolated branch only. Update this PROJECT_STATE.md at meaningful milestones, recording actual test/run statuses, remaining blockers, latest direct links and next recommended thinking level.

## CI conventions
Unit tests: python -m unittest discover -s arbitrage/tests -v (Python 3.12).
Pricing workflow triggers on arbitrage/** changes on feature/arbitrage-bot; specialized workflows trigger on their own path. Manual dispatch may be unavailable because workflows live only on feature branch. Check workflow runs by commit SHA, then jobs/logs; provide actual run IDs, no invented links. Do not expose confidential data. Artifact download between runs uses actions/download-artifact@v4 with actions: read, run-id, github-token. No need to touch main.

## Дополнение: сверка отдельных заявок (2026-12-20)
Добавлены arbitrage/order_reconcile.py (commit 921834b2e5e157ac75a7e60c0b6eccf342a8d00d) и 13 тестов (d7b76750e7cebffe244ca3d2bb3d7e6034767e06). ExpectedOrder требует account/broker/client ID, символ, сторону, количество лотов, API units per lot и prior cumulative fill. GET specific order only. inspect/assess возвращают evidence only, требуют явно проверенных единиц, отклоняют отсутствие заявки, регресс/дробные исполнения, неизвестные статусы и противоречия active list; никогда не разрешают торговлю. Не подключено к journal, не проверено на реальной отдельной заявке; actual positions, trade history, timestamps/atomicity, margin and permission gates remain unverified. Latest confirmed 192 tests; expected new count 205. CI: https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50654219865 (completed, success) Next: Instant to check CI, then High for trade-history and reconciliation integration. No AI Screener calls, no orders.
