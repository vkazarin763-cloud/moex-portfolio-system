# Проверки 2026-12-20
[Базовый запуск 600 секунд](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50640878420) завершился ошибкой. 1562 сообщения quotes. LKOH, GMKN и OZON запросили по три восстановления, успешных по два. Локально прошли все 8 исходных self-test и расширенный recovery_test с пределом 8.

[Actions 50660159879](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50660159879) успешно, без сети. Локально 6 проверок стратегии, интеграция координатора и отчёт прошли.
Создана отдельная схема impulse_hunter в Supabase, выполнена проба insert с повтором в транзакции и rollback. Получена одна строка, anon без USAGE. 8 unittest локально успешно, Telegram с имитацией HTTP.
