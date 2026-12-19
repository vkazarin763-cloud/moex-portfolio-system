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
