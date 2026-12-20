# Проверки 2026-12-20
[Базовый запуск 600 секунд](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50640878420) завершился ошибкой. 1562 сообщения quotes. LKOH, GMKN и OZON запросили по три восстановления, успешных по два. Локально прошли все 8 исходных self-test и расширенный recovery_test с пределом 8.

[Actions 50660159879](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50660159879) успешно, без сети. Локально 6 проверок стратегии, интеграция координатора и отчёт прошли.
Создана отдельная схема impulse_hunter в Supabase, выполнена проба insert с повтором в транзакции и rollback. Получена одна строка, anon без USAGE. 8 unittest локально успешно, Telegram с имитацией HTTP.

12 unittest локально прошли, включая сквозной синтетический сценарий частичный объём → сигнал движения → запись закрытия, проверку конца окна, повторных кадров и getMe без отправки.
Проверен YAML и вычислены 45 стартов за неделю 21–27 декабря. Интервал больше тайм-аута. Планировщик GitHub ещё не активен.
[50660530392](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50660530392) ошибка наблюдателя, все 10 стаканов исчерпали повторы. 30 снимков котировок, 0 свежих обновлений. Supabase verified, ключ 50660530392-1 подтверждён запросом. Telegram getMe успешен, отдельный чат отсутствует. После исправления 13 unittest и проверки стакана и повторов локально прошли.
[50660734297](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50660734297) выявил передачу нулевой длительности в recovery_test через окружение job. Переменная наблюдателя теперь задаётся только для сетевого шага.
[50660912096](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50660912096) Finam и Supabase прошли, 28 пустых снимков на 10 подключений без исчерпания попыток. Job завершился ошибкой Telegram URLError при диагностике. [50660971410](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50660971410) автономный запуск прошёл. Добавлен тест ограниченного повтора getMe, локально 14 unittest прошли.

## Итоговая проверка

[50661278584](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50661278584), workflow_dispatch, research/impulse-schedule-only 4db0645a, реализация e8820220. Успешны 8 self-test, 14 unittest, подключение Finam 120 с, Actions Summary, Supabase verified, Telegram getMe verified и загрузка артефакта. Независимый SQL-запрос подтвердил ключ 50661278584-1, версию e8820220, 10 инструментов, 30 сообщений котировок, 0 свежих обновлений и 0 сделок. Вечер воскресенья. Выделенного чата нет, отправка выключена. Плановый trigger schedule и активный рынок не проверены. Runner сообщил предупреждение о принудительном Node 24 для старых версий checkout, setup-python и upload-artifact.

## Активация 20 декабря 2026

GitHub API подтвердил main e65a7e51 и единственный изменённый файл .github/workflows/impulse-live-observer.yml. YAML побайтно совпадает с подготовленным 4db0645a. Проверены cron, тайм-аут, группа параллельности, неизменность расписаний других проектов. Время некоторых запусков moex-watch пересекается с Hunter. Сведения о раздельных методах и общей авторизации приведены в RESEARCH_LOG.

[Контроль 50662332669](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50662332669) из main через workflow_dispatch прошёл за 2 мин 24 с, включая 120 с наблюдения, 8 самопроверок и 14 unittest. Supabase verified. Независимый SQL-запрос подтвердил 50662332669-1, e8820220, 10 бумаг, 30 сообщений, 0 свежих обновлений и 0 сделок после закрытия рынка. Telegram getMe verified, delivery disabled. Первый cron ещё предстоит проверить.
