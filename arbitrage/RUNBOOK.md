# RUNBOOK

Из корня на Python 3.12 выполнить python -m unittest discover -s arbitrage/tests -v. Для WS нужен websockets>=14,<17 и FINAM_SECRET из FINAM_API_SECRET. После обрыва требовать новый снимок. Не восстанавливать исполнение по последней цене.

## Forward
- Workflow arbitrage-forward.yml. На исследовательской ветке push при изменении его файла проверяет запись билетов без фиксации тестовой транзакции и без вызовов Finam. Вариант для main закрепляет ревизию и запускает 300 с по будням 08:47, 12:47, 15:47 UTC. Ручной dispatch на main — 60 с. Задержка старта Actions возможна. После праздника не догонять пропуски задним числом.
- Секреты репозитория FINAM_API_SECRET и SUPABASE_DB_URL передаются разным шагам. forward.sql уже применён один раз. Не выполнять повторно. Нужен psycopg[binary]==3.2.13. Не печатать переменные окружения.
- Из чистого каталога checkout с GITHUB_RUN_ID и GITHUB_RUN_ATTEMPT выполнить python -m arbitrage.forward, затем python -m arbitrage.forward_paper и python -m arbitrage.forward_store. При сбое БД скачать архив запуска в пустой forward/ и повторить только последний шаг с доверенным report.json. Не менять run. Re-run в Actions создаст новое окно.
- Сводка в Actions Summary, telegram.txt для просмотра, strict.jsonl и отчёт в артефакте 30 дней. Проверка БД
```sql
select run, recorded_at, report->>'status', report->'strict_rows', report->'account_checks'
from moex_arb.windows where report ? 'models' order by recorded_at desc limit 20;
select run,pair,opened_ms,ticket->>'state',ticket->>'net_before_carry'
from moex_arb.paper order by opened_ms desc limit 20;
```
- empty_books означает пустые подписки при наличии других двусторонних книг. Проверить telemetry.books, gates, skew_ms и время сессии. degraded/error блокируют оценку. При обрыве использовать следующее независимое окно. При длительном сбое отключить только Arbitrage forward paper в Actions. Не ослаблять пороги.
