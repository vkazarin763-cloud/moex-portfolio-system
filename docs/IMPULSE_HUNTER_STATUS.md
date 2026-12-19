# MOEX IMPULSE HUNTER — журнал продолжения

Дата: 2026-12-19.

## Цель
Раннее обнаружение сильных движений акций MOEX в обе стороны по новостям (включая косвенных выгодоприобретателей и конкурентов), цене и объёму. Не обещает доходности. Эксперимент отдельный от долгосрочного портфельного движка.

## Ограничения
- Дополнительный бюджет 0 ₽: не покупать VPS, не подключать новые платные сервисы; GitHub Actions только в рамках доступных бесплатных минут.
- Использовать Finam, Groq (основной), GigaChat (резерв), Telegram и Supabase, если доступно; пока только чтение данных и виртуальные сделки, никаких реальных заявок в Impulse Hunter.
- Наблюдения на текущем рынке, без обязательных исторических бэктестов.
- Не менять существующие торговые процессы; акции, ликвидность, свежесть, доступность неквалифицированным инвесторам.
- Не сохранять токены в исходниках или логах.

## Текущий этап: 1 — проба потоков
Официальная документация: https://api.finam.ru/docs/grpc/ и https://api.finam.ru/docs/async-api/ .
SDK finam-sdk 2.26.0, импорт finam_trade_api. NewsService.GetNewsSources, SubscribeNews; MarketDataService.SubscribeQuote.
Добавлен ручной workflow .github/workflows/impulse-finam-stream-probe.yml (commit 9da972a87ba856d64cff290704eae34dd8f0e8f2). Использует существующее имя секрета FINAM_API_SECRET, не читает счета и не выставляет заявки, не пишет в Supabase, без LLM. Максимум 5 минут CI, без расписания. Проверяет источники, новости с backfill 2 часа и свежие события, котировки VKCO/SBER/YDEX. Логирует метки времени без полного текста новостей и секретов. Backfill не является замером live-задержки. Отсутствие событий в коротком тесте не доказывает отсутствия доступа.
Статус: workflow создан, фактическое исполнение и наличие событий пока не проверены. Запуск вручную: https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/workflows/impulse-finam-stream-probe.yml .

## Следующий шаг
Запустить workflow один раз, открыть лог, проверить auth, news_sources, news/quotes messages, terminal, live_publication_to_observer_seconds. Если нет свежих событий, повторить во время активной торговой сессии, только при наличии бесплатных минут. Если доступ есть, создать ограниченный наблюдатель с reconnect, дедупликацией, временем источника/получения, журналом пропусков и виртуальными сделками после появления сигнала. Измерять долю пойманных/пропущенных импульсов, задержку, остаток движения, ложные сигналы, чистый результат с комиссиями. Первичные пороги исследования (не доказаны): 0.7%/1 мин, 1.5%/5 мин, 3%/15 мин, относительный объём x2. Адаптировать к инструменту и сессии.

GitHub Actions не гарантирует постоянного бесплатного секундного мониторинга; длинные задания тратят квоту. VPS обсуждать только после измеримой полезности.

## Результат первого запуска — 2026-12-19
Run: https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50519188971 ; job 155880468601. CI success, SDK 2.26.0 installed, auth OK. Six news sources: finam, depositary, broker, announcement, company, events. News stream: 2 messages / 2 backfill items, first response 245 ms, 0 live news. Both items published 16:57 UTC, received at observer 17:45:58 UTC (approximately 49 min old); same published timestamp, not proof of distinct events. Quotes stream: 6 messages, first response 187 ms, individual symbol coverage and quote freshness not logged. Both streams ended with expected 30-second DEADLINE_EXCEEDED. No orders, LLM or database writes. Access to both streams confirmed, live publication delay and quote freshness not yet confirmed. Next: bounded forward observer during active trading session, logging per-symbol fresh quote/trade timestamps and new news IDs, without spending money or continuous scheduled CI. Do not equate first-response latency with live data latency. No new paid service purchased; actual remaining CI quota not verified.

## Этап 2 — наблюдатель (код добавлен, runtime ещё не проверен)
- impulse_hunter/observer.py: commit 535fe87f35244503bf904e4407e7cba93ff6beff.
- .github/workflows/impulse-live-observer.yml: commit 769e5f0319f5cf081641a795851b14a9814f99b4.
- Запуск: https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/workflows/impulse-live-observer.yml . Только workflow_dispatch, два параллельных gRPC потока, 120 секунд наблюдения, максимум 5 минут CI, максимум 3 ранних обрыва на поток. Новости без фильтра тикеров, replay 2 минут с дедупликацией (source,id,version), отдельно возраст публикации и provider received, только метаданные. Котировки VKCO/SBER/YDEX, отдельно timestamp, snapshot, свежие обновления (возраст 0–30 секунд), устаревшие/некорректные данные. Логируются подключения, обрывы, повторные попытки, итоговая статистика. Возраст quote timestamp не доказывает свежесть последней сделки. Нет реальных заявок, счетов, LLM, базы, расписания и новых сервисов. Логи CI — временный журнал, не долговременная БД. Пороги аномалий пока не включены, необходимо доказать пригодность данных прежде чем рассчитывать импульсы. Запускать при наличии бесплатной квоты, желательно в активные торги. Следующий шаг: проверить observer_summary, fatal_errors/retry_limit, fresh_updates по каждому тикеру, задержку новых публикаций; затем добавить детектор цены/объёма, журнал событий и оценку остаточного движения. Отсутствие свежих новостей за 120 секунд не доказывает неработоспособность. Не покупать VPS.

## Результат наблюдателя и этап 3 — 2026-12-19
Run https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50520108551, job 155883344929: success; 120 s, news 3 heartbeats, zero new items; quotes 9 snapshots (3 each VKCO/SBER/YDEX), all stale (6899–6994 seconds), no fresh updates, no unexpected disconnect. Both streams ended at planned deadline. No evidence yet of live news latency or fresh updates during active trading. No need to repeat on the same closed session.
Added impulse_hunter/detector.py (181930567988912fc51d100a1c580dd624fc2493), integrated in observer (d8e3572407136a7ae5f3241cff037f90e46899d4), self-test step in manual workflow (f99e54edfc7328e5b3a587baf0e3c8b221a102cb). Research candidates UP/DOWN from quote last, rolling thresholds 0.7%/60s, 1.5%/300s, 3%/900s; discard snapshots, stale/future/invalid/out-of-order quotes; no cross-reconnect or >30 s gaps; baseline tolerance 15 s; dedup while excursion remains above threshold. No volume confirmation yet (need trade/volume semantics), no executable signals. Synthetic self-test included but not executed yet; no historical backtest. The existing 120 s run can validate only the 60 s window on live data, 5/15 min require longer observation. Next: manual run of same live observer during active trading with free quota; inspect freshness and self-test, then validate trade volume, expand universe, and add durable journal and news analysis. Do not schedule paid or long jobs yet. No purchases or real trades.
