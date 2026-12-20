# Запуск
Из корня выполнить
```bash
for module in market_state book_probe detector catalyst paper paper_coordinator recovery_test report; do python impulse_hunter/$module.py || exit 1; done
```
В Actions выбрать Impulse Hunter - Live observer и нужную ветку. 0 выполняет автономные проверки. Для рынка нужны FINAM_API_SECRET и ненулевое время. При retry_limit смотреть resync_requests и resync_recovered по символам. При сомнении перейти на 3 бумаги и остановить расписание.

## Эксплуатация

Для локальной проверки также выполнить `python -m unittest discover -s impulse_hunter`. В Actions режим 120 с проверяет соединения, 600 с позволяет проверить вход по 60-секундному импульсу после прогрева объёма. Для регулярной работы предусмотрены 10 бумаг и 1200 с. GitHub запускает cron только из основной ветки и может задержать или пропустить запуск. Будни, каждый час в 10:07–18:07 МСК включительно, без календаря праздников. Для паузы задать Actions variable IMPULSE_PAUSED=1. Ручной режим остаётся доступен.

На main workflow извлекает только каталог impulse_hunter по фиксированному SHA. Для обновления сначала проверить ветку ручным dispatch, затем согласовать новый SHA. Сохранить ветку с реализацией. Для отката восстановить предыдущую версию одного YAML. Не переносить другие проекты.

Для БД используется существующий Actions secret SUPABASE_DB_URL через TLS. schema.sql уже применён, повторять не нужно. Если сохранение завершилось ошибкой, проверить доступ к схеме и ключ запуска в Supabase, скачать агрегаты hunter-<run_id>-<attempt> из Actions за последние 30 дней. Повторный запуск собирает новое окно. При потере runner до фиксации сессии детали сделок не восстанавливаются.

```sql
select run_key, recorded_at, summary->'paper'->'strategy' as stats
from impulse_hunter.sessions order by recorded_at desc limit 10;

select run_key, t->>'symbol' as symbol, t->>'reason' as reason,
       (t->>'net_pct')::numeric as net_pct
from impulse_hunter.sessions cross join lateral jsonb_array_elements(trades) t
where t->>'status' = 'closed';
```

Telegram использует TELEGRAM_BOT_TOKEN. Только после согласования получателя установить отдельный секрет IMPULSE_TELEGRAM_CHAT_ID и переменную IMPULSE_TELEGRAM_DELIVERY=approved. Для отключения удалить переменную. Общий чат других роботов не используется. Проверить получение первого сообщения в целевом чате.

## Диагностика

- Пустые снимки вне торгов увеличивают empty_snapshots. Если есть снимки и нет fresh_updates, это не проверка активности рынка.
- При росте hypotheses_disagree или receive_gap_reset сравнить resync_requests с resync_recovered. Проверить наличие свежих дельт. Не восстанавливать цену вручную.
- При сбое авторизации проверить наличие соответствующего секрета в настройках GitHub Actions. Не печатать переменные окружения, URL подключения и токены.
- Сетевой сбой выключенной диагностики Telegram после повторов отмечается предупреждением. При включённой доставке проверить статус шага Persist and notify и целевой чат. Повторный запуск workflow не повторяет старое сообщение.
- Планирование может быть автоматически приостановлено GitHub при длительной неактивности публичного репозитория. При отсутствии окна проверить Actions, наличие cron в основной ветке, IMPULSE_PAUSED и очередь impulse-finam-stream-probe.
