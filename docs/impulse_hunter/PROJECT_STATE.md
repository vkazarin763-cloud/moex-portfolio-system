# MOEX IMPULSE HUNTER · 20 декабря 2026

Рабочая ветка [research/impulse-paper-automation](https://github.com/vkazarin763-cloud/moex-portfolio-system/tree/research/impulse-paper-automation). Продолжение main на 53141b3d. Ветка research/moex-impulse-hunter на 529ad72e не содержит актуальной реализации. Отдельного PROJECT_STATE в исходной версии не было. [Предыдущие этапы](../IMPULSE_HUNTER_STATUS.md) и [результаты текущих проверок](TEST_RESULTS.md).

## Реализовано

- Подписки Finam на котировки, новости и отдельные стаканы 3 или 10 акций. Частичные обновления, проверка времени и восстановление каждого стакана независимо.
- Детектор 0,7% за минуту, 1,5% за пять минут и 3% за пятнадцать минут. Стратегия требует ускорения объёма x2 и проверки ликвидности. Вход и выход только виртуальные. Сохранено контрольное исследование без фильтра объёма.
- Запись завершённого окна из Actions проверена в закрытой схеме Supabase. Проверка Telegram getMe прошла. Отправка отключена, выделенный чат отсутствует.
- [Изменение только workflow](https://github.com/vkazarin763-cloud/moex-portfolio-system/compare/main...research/impulse-schedule-only) для активации из main. Код закреплён на e8820220. Расписание требует согласования.

## Следующий шаг

Проверить [последние запуски](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/workflows/impulse-live-observer.yml). В основную торговую сессию проверить первое автоматическое окно либо при отсутствии расписания запустить research/impulse-schedule-only с universe=10, observation_seconds=600. Проверить fresh_updates, paper_eligible_frames, volume_feature_coverage, retry_limit и запись run_id-attempt по [инструкции](RUNBOOK.md). При наличии сделок сверить закрытия с trade_end. Не повторять проверку закрытого рынка ради получения сделок.

До проверки в активные торги неизвестны надёжность восстановления после нескольких разрывов, частота входов и результат стратегии. Нет переноса позиций между окнами. Требуются согласование адресата Telegram, настройка выделенного чата и подтверждение доставки. Реальные заявки отсутствуют.

Итоговый ручной запуск [50661278584](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50661278584) успешно проверил транспорт и сохранение данных вне торгов. Для активации подготовлена только ветка research/impulse-schedule-only на 4db0645a. Основная ветка не изменена.
