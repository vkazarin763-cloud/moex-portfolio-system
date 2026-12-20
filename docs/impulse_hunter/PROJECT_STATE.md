# MOEX IMPULSE HUNTER · 20 декабря 2026

Рабочая ветка [research/impulse-paper-automation](https://github.com/vkazarin763-cloud/moex-portfolio-system/tree/research/impulse-paper-automation). Продолжение main на 53141b3d. Ветка research/moex-impulse-hunter на 529ad72e не содержит актуальной реализации. Отдельного PROJECT_STATE в исходной версии не было. [Предыдущие этапы](../IMPULSE_HUNTER_STATUS.md) и [результаты текущих проверок](TEST_RESULTS.md).

## Реализовано

- Подписки Finam на котировки, новости и отдельные стаканы 3 или 10 акций. Частичные обновления, проверка времени и восстановление каждого стакана независимо.
- Детектор 0,7% за минуту, 1,5% за пять минут и 3% за пятнадцать минут. Стратегия требует ускорения объёма x2 и проверки ликвидности. Вход и выход только виртуальные. Сохранено контрольное исследование без фильтра объёма.
- Запись завершённого окна из Actions проверена в закрытой схеме Supabase. Проверка Telegram getMe прошла. Отправка отключена, выделенный чат отсутствует.
- [Код закреплён на e8820220](https://github.com/vkazarin763-cloud/moex-portfolio-system/tree/e8820220646bfbc070bc0531dfd0a3a84a07b5cb/impulse_hunter). Активировано с согласия владельца в [main, e65a7e51](https://github.com/vkazarin763-cloud/moex-portfolio-system/commit/e65a7e519464ee969a2a446e9c7b70ecfdff48a6). Изменён только impulse-live-observer.yml.

## Автоматический режим

GitHub Actions, cron `7 7-15 * * 1-5`, по будням 10:07–18:07 МСК, 9 окон по 1200 секунд. 10 инструментов, тайм-аут 25 минут. Telegram выключен, выполняется только проверка getMe. Реальные заявки отсутствуют. Частота и продолжительность не менялись. [Расчёт затрат и пересечений](RESEARCH_LOG.md).

[Контроль из main](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50662332669) прошёл. В Supabase подтверждена сессия 50662332669-1, в журнале подтверждено отключение доставки Telegram. Вне торгов свежих обновлений и сделок не было.

## Следующий шаг

Проверить [первый запуск schedule](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/workflows/impulse-live-observer.yml?query=event%3Aschedule) после 21 декабря 2026 10:07 МСК. Возможна задержка GitHub. Workflow имеет статус active. API переменных вернул 403, значение IMPULSE_PAUSED независимо не прочитано. При пропуске job проверить этот флаг. Не считать ручной dispatch подтверждением cron.

Сверить fresh_updates, paper_eligible_frames, retry_limit, volume_feature_coverage и ключ run_id-attempt в Supabase по [RUNBOOK](RUNBOOK.md). Проверить окна с одновременным запуском moex-watch на ошибки авторизации и 429. Если получены реальные виртуальные события, проверить trade_end и долю прерванных сделок. Изменять длительность только после оценки активной сессии и отдельного решения. Пока нет подтверждения прибыльности.
