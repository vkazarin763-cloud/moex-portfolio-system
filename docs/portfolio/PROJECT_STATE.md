# Долгосрочный виртуальный портфель
Рабочая ветка portfolio/autonomous-paper-v1 от 4b7a7dba. Корневой PROJECT_STATE.md содержит историю исследований. Реальный транспорт отсутствует. Telegram выключен. Для main допустим только отдельный согласованный запускатель, полное слияние удалило бы чужие файлы.

## Срез 20 декабря 2026 года
Ревизия приложения 7c315177. Проверка [50672015200](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50672015200) успешна. Запросы чтения Finam, новости, публичный ISS, хранение и отдельная проверка GigaChat выполнены. Доступны мониторинг и симулятор с блокировками. Полный автономный цикл допуска бумаг не готов. В verified нет подтверждённых наборов данных. Автоматический поставщик брокерских разрешений, условий займа, проверенной цены на горизонте года и корпоративных корректировок не подключён. Не считать пустой портфель доходностью 0%.

На 19:51 UTC у 259 бумаг нет проверенной строки, VEON-RX не сопоставлена с группой. По первому запуску пересчитаны три источника. Во втором X5 недоступен, охват раскрытия частичный. changed отражает и сбои. Новые показатели не доказаны. Необходимо продолжить с ROADMAP.md. Проверить наблюдения открытой сессии.

## Активное расписание
Ветка portfolio/launcher-v1 от main 38519e2f содержит один файл .github/workflows/lt-portfolio-paper.yml, коммит 09abf959. Сверить SHA при последующих изменениях. Согласовано добавление только этого файла в main. Запускатель читает фиксированную ревизию приложения. График в Москве по будням, с возможными задержками GitHub Actions.

| Задача | Время МСК |
| --- | --- |
| Мониторинг ISS | 11:21, 14:21, 17:21 |
| Новости Finam | 10:36, 15:36 |
| Источники и годовые пары | Понедельник 08:19 |
| Проверка виртуальной ребалансировки | Вторник 16:16 |

Существующая задача исследований 05:40 МСК на main работает независимо. Новый запускатель активирован. Telegram не включён, торгового транспорта нет.

Запись monitor ревизии 3 относится к диагностике отказа 50671702499 на предыдущем SHA. Запускатель закреплён на проверенном 7c315177. Непрерывная торговая сессия ещё не наблюдалась.

## Активация 20 декабря 2026 года
Согласованный 09abf959 опубликован в main поверх 38519e2f. Изменён только .github/workflows/lt-portfolio-paper.yml. GitHub Actions ID 461710719, state active. SHA приложения 7c315177, параметры виртуального капитала и риска прежние, предварительные. Торговля и Telegram отключены. Новую разработку автоматизации данных вести отдельно.

## Сбор данных на 7171df87
Контроль main [50672500444](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50672500444) выполнен вручную через dispatch. Первый триггер по времени пока не наблюдался. Новые расчёты RFSD находятся только в рабочей ветке. Переход на них в активном расписании потребует отдельного решения. Код не публикует данные в verified.

[Реестр](data/metrics.csv) содержит 3 103 строки, из них 2 205 с привязанной датой корректировки. [Сводка потоков](data/cashflow.csv) охватывает 217 групп за два года. [Годовые изменения](data/changes.csv) доступны для 86 ИНН. [Отдельная выборка раскрытий](data/issuer_metrics.json) содержит 51 наблюдение из уже собранных материалов четырёх эмитентов, возможны повторения одной публикации. Подробности и ограничения в [описании данных](data/README.md).

## Возобновление 21 декабря 2026 года
После 95e22ca1 был сохранён 443c7bea с диагностикой единиц. Остановка по лимиту произошла до пакетной загрузки. Локально сохранились disclosure.py, таблицы и два архива GAZP. Загрузку возобновили с этого кеша. Новый модуль изолирован от main и торгового контура.

## Годовой модуль после 6c2d2af0
[Реестр за 2025](data/annual.json) содержит 36 тикеров, 72 попытки отдельно по РСБУ и МСФО. Из 29 полученных документов группы извлечены 15 итоговых операционных потоков и 9 расчётных FCF. Из 28 документов юрлиц получены пять пар 4100 и 4221 с подтверждённым кодом 384. Обе строки совпали с RFSD у GAZP, MTSS и AFLT. Для FEES и HYDR нет соответствующих чисел в снимке RFSD. Статус quality_or_scope у AFLT сохранён. Исторический реестр не исправлялся.

Все записи закрыты для решений. У группы проверено совпадение названия с заголовком источника и связь тикера с реестром. ИНН в поле issuer не доказывает тождество периметров. Не установлены дата первой публикации и полный состав консолидации. Автоматический сбор подготовлен отдельно от исполнения.

## Состояние на 21 декабря 2026 года, 02:47 UTC
Проверенный модуль 5fbc86bb и [отдельное изменение запуска 48cac2b8](https://github.com/vkazarin763-cloud/moex-portfolio-system/compare/main...portfolio/launcher-ifrs-v2) сохранены. Обновление не активировано. Действующий main 09abf959 по-прежнему запускает приложение 7c315177. После согласования переносить только изменение lt-portfolio-paper.yml из portfolio/launcher-ifrs-v2. Задание annual-evidence запускается по понедельникам в 05:19 UTC либо при ручном research и пишет отдельный 30-дневный артефакт без секретов. При первом запуске проверить доступ с GitHub Runner и полноту annual-week.json. Не повторять массовую загрузку за 2025 без необходимости.

## 21 декабря 2026 03:00 UTC · активация
main продвинут на 48cac2b8 без других изменений. [Контроль](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50717874855) успешен, paper и annual-evidence завершены. В логе 10 попыток по пяти эмитентам, извлечён только RUAL МСФО. Артефакт 17403505912. Автоматический триггер по времени отдельно не проверен. Новые модули bootstrap и scans только в ветке пилота.

## 2026-12-21 03:03 UTC · первичный проход после ce42fc8d
data/inventory-2025.jsonl содержит 217 уникальных групп. Получены 207 таблиц, ссылки на 170 отчётов 2025 года, 188 CFO за 2025 и 187 пар CFO. Девять 404 и один 308. С кешем прежней выборки обход занял около четырёх минут. Это инвентаризация, не полная загрузка PDF. Далее загрузить отсутствующие документы партиями, проверить альтернативные тикеры для пропусков. Новых действий main не было.

## 2026-12-21 03:10 UTC · очередь после ab4d211b
324 назначения из inventory-2025.jsonl. Первый локальный проход дал 93 записи с учётом прежнего annual.json. Состояние data/queue.json обновляется атомарно по ключу ИНН/год/Fileid. Сбор продолжается. Получение документа задаёт только верхнюю границу момента доступности для текущего наблюдения.

## 2026-12-21 03:17 UTC · завершён проход 324 записей
В data/queue.json 322 проверенных PDF с SHA-256 (включая 29 из annual.json), ZAYM 2025 и VSMO 2024 вернули 404. Страницы 1–32. Извлечены 44 CFO, 23 proxy. Остальные причины остановки включают отсутствие подтверждённого имени (87), неопределённые строки (85), отсутствие текста (81), отсутствие признака МСФО (25). Эти категории не исключают сканов в других группах. Для повторного прохода ставить retry только целевым записям, не загружать всё заново. Исходный кеш /tmp/lt-disclosure на этой машине. Другие среды могут его не иметь.

Мост TTM подключён только в пилоте. Подтверждённых комплектов для отбора нет. X5 требует проверки периметра и оговорок обзора, RUAL в USD, YDEX имеет дату релиза без достаточных данных для TTM. Действующий main остаётся 48cac2b8.

## 21 декабря 2026 03:40 UTC · после 5242b2e8
Новые проходы в рабочей ветке. bulk распознаёт заголовки 20 страниц 81 скана и выбирает до двух страниц ОДДС. Кеш OCR в /tmp/ocr81 по SHA-256. discover26 обходит disclosure.ru по ИНН, quarterly собирает открытые квартальные таблицы и ссылки. Локальные точки /tmp/lt26.json и /tmp/sl26. Эти источники служат для поиска, не для исполнения.

## 21 декабря 2026 03:49 UTC · автоматическая очередь v2
Состояние Git в отдельной ветке [portfolio/financial-state-v2](https://github.com/vkazarin763-cloud/moex-portfolio-system/blob/portfolio/financial-state-v2/progress.json), начальная точка c1b4782, после контрольного пакета 9efa654. Не сбрасывать её из пилота. 367 разных PDF (322 годовых и 45 промежуточных) обработаны. 223 промежуточных задания остаются. Из них ещё не извлекались данные. Поиск по 217 группам дал 191 группу с колонками 2026 года, 188 с хотя бы одной ссылкой. Снимки в data/quarter-index.jsonl, data/disclosure-search.json. Обновлённый запускатель готовится отдельно. main 48cac2b8 без изменений.

Каталог data/reprocessed.json содержит 322 годовых результата. data/interim-review.json содержит 45 результатов 2026. Только статус кандидата, в том числе при пустых issues. 81 скан прошёл распознавание заголовков, у 69 выбраны страницы. Строгая проверка на сканах не подтвердила ни одной пары чисел. Восстановление ранее неизвестного названия для 27 из 87 случаев предварительное. Состав группы не подтверждается именем. Портфель не пополнялся.

Ветка активации portfolio/launcher-financial-v3, 369e7bb6. Статус — ожидает согласования. После разрешения перенести только .github/workflows/lt-financial-queue.yml, проверить dispatch и изменение отдельной ветки состояния. Не повторять первичную загрузку и массовое OCR. См. последнюю секцию RUNBOOK.md.

## 21 декабря 2026 07:51 UTC · активировано
main продвинут fast-forward с 48cac2b8 до 369e7bb6. Добавлен только .github/workflows/lt-financial-queue.yml. Предыдущий статус ожидания разрешения закрыт. [Контрольный dispatch](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50754555890) успешен. Состояние portfolio/financial-state-v2 на ff686a86, 377 результатов, 213 в очереди на момент проверки. Состояние меняется автоматически. Не восстанавливать устаревшие снимки поверх него. Действует запуск в :53 UTC каждый день. Только переход на редкое расписание ещё требует отдельного согласования.

## 21 декабря 2026 15:09 UTC · интеграция
Ветка portfolio/research-cycle-v1 от d050781b, наследует PR 225. PR 223 и 225 открыты как draft. Проверены main 369e7bb6, очередь ff686a86 (377 PDF, 217 групп, 191 квартальная карточка с данными). Supabase lt_paper_v1 только чтение, book и verified ревизии 0, позиций и подтверждённых комплектов 0. Исходные расчёты восстанавливаются по связанным SHA архивов 50668525830, 50669189530, 50669687467, 50670162522 и обзора 50772123321. Прежние выводы моделей не считать обновлёнными по мере поступления новых PDF.

## 21 декабря 2026 15:12 UTC · первый сквозной прогон
Снимок 14df829c восстановлен из пяти архивов [50830435183](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50830435183) с проверкой SHA. Локальный cycle по ff686a86 связал 259 бумаг со 217 группами, VEON-RX вне привязки. 91 документ 60 групп прошёл техническую нормализацию для исследований. Сверка периметра не завершена. 29 отраслевых маршрутов, 6 расчётов чувствительности денежных потоков по годовым PDF. Оценок ожидаемой доходности 0. Торговый контур не вызывается.

## 21 декабря 2026 15:15 UTC · связанная оценка
Поверх 74105127 подключены проверка исходных сценариев стоимости и прогноз из годовых драйверов RTKM. Снимок data/readiness.json использует очередь ff686a86 и публичные данные 50772123321. Из 377 записей 91 по 60 группам имеют пригодные для диагностики строки. 5 предварительных TTM, из них 3 по отдельным строкам и 2 комплекта денежных потоков. 22 отраслевых дополнения, 29 отраслевых маршрутов. 16 условных сценариев для 6 компаний, 48 и 12 сценарных проверок в сохранённых артефактах. Готовых прогнозов для инвестиционной оценки 0.

## 21 декабря 2026 15:17 UTC · контекст и границы расчёта
[50831688506](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50831688506) успешно связал 377 документов и обзор 50772123321. Для RUAL и PLZL добавлен отдельный арифметический пересчёт фиксированного валютного потока по датированному курсу ЦБ без предположений о влиянии курса на бизнес. ИИ и метки новостей не снимают требование независимой проверки. Следующий отчёт обновляет переменные рыночные ограничения даже при повторном использовании расчётов по всем эмитентам.

## 21 декабря 2026 15:18 UTC · итоговый контроль
Проверенный код 3448fcd4, [CI 50832019379](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50832019379), [полный отчёт](data/readiness.json). Сырые финансовые документы и предварительные сценарии не являются разрешением для инвестирования. Для следующего этапа см. ROADMAP.md. Нет изменений main, Supabase, очереди, чужих задач или расписаний.

## 21 декабря 2026 16:15 UTC · архив МСФО
От a3b8d4da и состояния ff686a86 проверены 91 документ 60 групп. В [реестре](data/archive-audit.json) 77 точных повторных извлечений по 51 группе, 12 расхождений с текущим парсером и 2 ошибки чтения. Проверены хеши контейнера и PDF, заголовки таблиц, период, валюта, масштаб и строки. Совпадение не доказывает неизменность состава группы. Смена записи сбрасывает статус в pending.

## 21 декабря 2026 16:17 UTC · вторая проверка
Дополнительный годовой парсер ОДДС воспроизвёл ещё 11 из 12 спорных документов. Итого 88 из 91, хотя бы один у 59 из 60 групп. TGKN требует разбора различий, ELMT и EELT требуют восстановления кеша. Состав группы по-прежнему требует подтверждения.

## 21 декабря 2026 16:19 UTC · годовые сценарии
В readiness.json появились analysis.projection и projected_issuers. Семь наборов по три условных варианта. Число одобренных прогнозов и оценок остаётся нулевым. Тест изменения CFO NVTK снял его новый расчёт и сохранил 216 карточек. Сверка выпуска X5 по ISIN совпала с сайтом, дивидендная база меньше выпуска на 25 575 922. Состав собственников и количество в обращении не установлены.

## 21 декабря 2026 16:21 UTC · закрытие сверки документов
После bc8322d8 все 91/91 документов 60 групп воспроизведены. Для TGKN использовано исходное написание названия из реестра той же группы. Для ELMT и EELT загружены только отсутствовавшие архивы 1943441 и 1943545 с e-disclosure, хеши совпали. В [индексе проверок](data/archive-audit.json) 40 полных балансов, 20 расчётов CFO минус покупки и 19 разложений долга. В [отчёте](data/readiness.json) 0 подтверждённых периметров, 0 полных прогнозов с допуском и 0 проверенных справедливых стоимостей. Хеши доказывают совпадение версий. Они не подтверждают правильность экономической трактовки, дату публикации или непрерывность периметра.

Сценарии SBER дополнены расчётом ЧПД за календарный 2027 год и нормированным примером кредитного риска. Для NVTK отдельно рассчитана чувствительность прибыли без курсовых разниц к рублёвой цене при постоянных объёмах, структуре и маржах. Не смешивать её со сценариями CFO. Дальше требуется сверка промежуточного ОДДС PHOR, казначейских пакетов X5 и графиков погашения долга. Исследовательские расчёты остаются вне торгового интерфейса.

[Контрольный запуск 434d5704](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50844828317) успешно завершён. [Сценарии и допущения](RESEARCH_LOG.md) и [порядок восстановления сверки](RUNBOOK.md) обновлены.

## 21 декабря 2026 17:00 UTC · первичные данные после e938eb1e
В priority_evidence.json зафиксированы показатели и источники шести групп. Для PHOR сверены ОДДС и оговорка о сегментах. В X5 примечания 1, 6 и 17 раскрывают существенные дочерние организации, приобретения и выпуск. Для RTKM сопоставлены BS и Non IFRS, для МТС выделены индивидуальные показатели банка. Для PLZL доступен PDF вместо недоступной HTML-страницы. Обе страницы результатов и прогноз Сбера вернули HTTP 503. Ограничения на допуск не менялись.

## 21 декабря 2026 17:02 UTC · денежные потоки и финансирование
На основе a480141f рассчитаны три варианта PHOR, X5, MTSS и RTKM. Отдельная секция analysis.economics использует покомпанейную ревизию. PHOR за 12 месяцев по сентябрь показал −59,754 млрд руб. после покупок, капитализированных процентов и аренды. У X5 за 12 месяцев по июнь после исключения положительного вклада оборотного капитала остаётся 11,308 млрд руб. Сверено 740,515 млрд чистого долга RTKM. Из TTM прибыли до налога МТС исключено 53,259 млрд руб. На этом этапе нет независимого допуска.

## 21 декабря 2026 17:05 UTC · семь расчётов
После 2edee4b7 в analysis.economics добавлены SBER, NVTK и PLZL и условный расчёт X5. Входы и допущения разделены. 7 групп × 3 условных варианта, 5 пар годовых денежных отчётов с расчётом покрытия инвестиций. Годовые потоки PHOR и X5 содержат прогноз результата и денежный остаток. Полнота периметров, финансирования и распределяемой прибыли не доказана. Ноль завершённых подтверждённых прогнозов и независимых оценок. Код для допуска в виртуальный портфель не менялся.

[Код 18683060 и контроль CI](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50853566022) прошли 6 тестов. [Расчёты и ограничения](RESEARCH_LOG.md) записаны. Дальнейший приоритет — отчётность Сбера с RWA, инкассация дебиторской задолженности PHOR, актуальная структура акций X5, графики финансирования и сегментные данные. Сценарный расчёт X5 использует знаменатель на 30 июня и декабрьскую кривую только для чувствительности. Расписания и main не менялись.


## 21 декабря 2026 · упрощение исследовательского контура
Продолжение от d6c55847 в portfolio/research-cycle-v1. В существующий portfolio_readiness.py добавлен предварительный слой наблюдения: сопоставление датированных архивных показателей (не более 210 дней от конца периода), отдельные банковские индикаторы, один показатель на ось, список свежих воспроизведённых документов. Полная оценка стоимости не нужна для наблюдения. При неоднозначном источнике, устаревании или отсутствии второго показателя итоговое направление бизнеса не назначается. Архивные сравнения и ожидающие визуальной проверки источники разделены; это не подтверждение сопоставимости периметра. Никаких LONG/SHORT, весов, заявок, изменения book/verified, брокерских запросов или включения расписаний. Существующая строгая paper/strategy.py не изменена. Добавлен целевой тест в test_linked_cycle.py; результат CI фиксируется после завершения. Следующий шаг: проверить реальные наблюдения и интегрировать существующие источники актуальных новостей и котировок только для чтения; не превращать улучшение бизнеса в инвестиционную доходность без ценового контекста.

Контроль b66cabaf: [CI 50857338376](https://github.com/vkazarin763-cloud/moex-portfolio-system/actions/runs/50857338376), linked success, 7 тестов, артефакт linked-readiness 17462038652. На актуальном состоянии 387 записей (+10), 96 нормализованных документов, 64 группы, 91 воспроизведённый документ. Предварительные наблюдения 20 групп, 5 с двумя и более сравнительными осями, 4 с архивными сравнениями из источников со статусом reviewed (не независимый допуск). 0 подтверждённых оценок стоимости, 0 ожидаемых доходностей, торговые блокировки не менялись. Пересчёт 217 групп необходим из-за изменения кода; повторного сбора PDF в CI не было. Следующий этап: использовать этот список в изолированном наблюдении с текущими котировками и новостями; не выдавать тренд бизнеса за сигнал LONG/SHORT. Рабочий режим после архитектурной проверки: Instant для подключения существующих read-only интерфейсов, High только при необходимости изменения методики принятия решений.

Добавлен read-only контекст наблюдения: MOEX ISS и GET news из существующего paper store, без вызова ИИ или записи в Supabase. Свежесть котировок 120 секунд, новостей 6 часов; отсутствие данных не считается положительным сигналом. Проверка CI ожидается. main не изменён.

CI 50858122147 success: 7 tests, 20 news contexts, 0 fresh liquid MOEX quotes, artifact 17462523142. Причина нулевого результата не установлена. Добавлена ограниченная диагностика Finam Trade API SBER через существующий read-only broker.probe: только last и timestamp, без счёта, заявок и AI Screener. Не подменяет bid/ask и ликвидность. CI ожидается.

CI 50859195216 success: SBER last 267.56 RUB, quote timestamp 17:34:52.390731Z, age 0.557699s; 7 tests. Расширена диагностика на тикеры списка наблюдения, максимум 40 GET за запуск, одна авторизация, пауза 0.25с, timeout 5с. Finam last/bid/ask сохраняются отдельно от MOEX и не меняют допуск. CI ожидается.

CI 50859563933 success: 22 instruments queried, 16/20 issuers fresh last, 18 fresh bid/ask instruments, 7 tests, artifact 17461159618. Добавлен отдельный research-hypotheses.json: динамика бизнеса, исходные сравнения, новости, свежие двусторонние котировки со спредом <=0.5%, явные пробелы. Это исследовательские гипотезы, не LONG/SHORT и не целевые веса. Порог спреда наследуется от paper.market. CI ожидается. High требуется для методики доходности и портфельных решений; main и live book не изменены.

CI 50860201589 success: 20 hypotheses, 5 trends, 17 issuers with fresh two-sided quote spread <=0.5%, 19 instruments fresh bid/ask. Расширен research-hypotheses.json до всех mapped issuers: evidence_review и coverage_only; unmapped instruments отдельно в report. 40 quote request cap retained, no AI calls or trading. Coverage-only is inventory, not completed fundamental analysis. CI pending.

Existing issuer_analyst_research.call wired into linked workflow. One new issuer per run, Groq then GigaChat except moderation, exact packet+prompt cache, validated evidence IDs, dated results separate from trading. No order or allocation. CI pending. Cache migration may miss prior report cache; existing repo fallback retained.

CI 50863718434 success: 217 inventory, 5 comparable candidates, 1 Groq review HTTP200 915 tokens (670 prompt/245 completion), 14 issuers fresh last. User reports Groq 200k tokens/day and larger GigaChat allowance. Increased new review cap to five per run, 22s Groq pacing, provider rate-limit circuit breaker, 360s soft admission deadline and 12min job timeout. Shared daily quota not centrally measured. No additional critic calls yet, no trades. CI pending.

CI 50864314923 success: five Groq reviews, 4532 tokens, 17 issuers fresh last. Found cache save only included report.json despite restore listing analyst-cache.json; fixed save/restore symmetry. Added existing GigaChat critic, exact source+prompt+items cache, one new issuer per run initially, no promotion. Previous five reviews may need one repeat because cache was not saved. CI pending. Main unchanged.

CI 50865637325 success: Groq 5/5, 4510 tokens, cache saved. Critic 0/10, one attempt, no HTTP status logged. Added sanitized status logging and unified portfolio research input with source identity check, full universe, analyst/critic and archived analysis, no directions/weights or execution. This is an input contract, not a portfolio selection policy. Main unchanged. CI pending.

CI 50866917891 success: 217 unified portfolio inputs, 5 cached analyst reviews, zero new Groq calls. Critic failed_SSLError before HTTP. Reuse existing Russian trusted CA bundle only in critic step; TLS verification stays enabled. Existing paper/book.py already implements virtual fills, costs, NAV, PnL, dividends, borrow, drawdown and benchmarks. No duplicate book implementation. Existing strict verified input contract still blocks experimental positions; selection policy pending. CI pending.

CI 50867389825 success: cached Groq 5/5, GigaChat OAuth and completion HTTP200, empty content (JSON diagnostic length0), no critique. Linked workflow now uses plain text JSON mode of existing critic, retains exact validator, one call only, explicit empty_content status. Default structured mode unchanged for other callers. No trade or portfolio policy changes. CI pending.

CI 50867792289 success: GigaChat OAuth/chat HTTP200, text JSON mode validated 2 critiques for one issuer, Groq 5 cached/0 calls, unified input 217. Increase bounded critic coverage to five issuers per run, retain cache and no promotion. Four issuers pending. Main unchanged. Portfolio selection methodology pending.

CI 50868099089 success: 6 validated critiques across 3 issuers (one cached), two JSON failures, 217 inputs. Add explicit WATCH/INSUFFICIENT states, research reasons and unchanged strict per-instrument blocks. No direction or allocation until selection policy defined. CI pending. Main and live DB unchanged.

Add isolated experimental-paper.json initialization using existing paper.book.initial. Assumed virtual capital 1m RUB matches existing paper default. Initialization only, explicitly nonpersistent, zero fills, no Supabase writes. Selection and durable ledger still pending; no claim of operational portfolio. CI pending.

User revised experimental virtual starting capital to 100,000 RUB. Existing strict paper book unchanged. CI pending.

CI 50869332570 success: EXPERIMENTAL PAPER 0 100000; WATCH 5, INSUFFICIENT 212; four critics cached, one JSON failure. Restore experimental ledger from latest successful branch artifact; fail closed if absent, invalid or nonempty until accounting enabled. Serialized workflow runs, 30-day artifact retention, no live DB writes. CI pending. Not durable beyond artifact retention.

CI 50869823092 success, restored empty ledger. Add conditional price diagnostic for single-class issuers using archived scenario PV and Finam last fresh at capture only. Withhold multi-class and missing quotes; no expected return, direction or execution. Unverified share basis and withheld scenarios explicit. CI pending.

CI 50870166413 success: PRICE DIAGNOSTICS 6 3; experimental cash 100000, zero positions. Add scenario bias classification only for complete ranges of >=3 scenarios, compare raw decimals, no arbitrary return threshold, no orders. CI pending. Actual selection, fresh execution quotes and accounting pending.


## 2026-12-21 — Finam screener initial archive
Research branch only. 31 pages (000–030), 308 returned rows, nine requested metrics per row, stored under `docs/portfolio/data/finam-screener/`. Last page has_more=false. Page 000 was retrieved again after the last page; live pagination is not an atomic snapshot. Reporting dates are missing; duplicates, issuer mapping, nulls and metric consistency still need validation. No verified promotion, allocation or orders. Next: offline universe join and coverage audit, then integrate preliminary metrics. Experimental capital remains RUB 100000. No new paid service.

CI 50876176678 success: offline screener archive 308 unique IDs and tickers, 253 matched instruments, 211/217 issuers, 55 archive tickers outside mapped universe. Reporting period unknown, ticker-only identity, preliminary metrics only. Experimental book empty, RUB 100000. Next integrate sector-aware screening; no new Finam calls needed for archived metrics.

CI 50876831456 success: preliminary metric screen WATCH 211, INSUFFICIENT 6, relative PE comparisons 16. Finam GICS sector archive now complete: 308 returned rows in sectors-000.json, sectors-001-012.json, sectors-013-030.json; first page transcribed from prior tool response. Next join by security_id and ticker, validate conflicts, use GICS separately from existing detailed sector model. No real orders; virtual book still empty at RUB 100000.

CI 50879261540 success: GICS coverage 211/217, relative PE 122. CI 50879712368 success: combined research WATCH 211, INSUFFICIENT 6; PE below/above median 57 each, equal 8, unknown 95. CI 50880430836 success: experimental directional hypotheses LONG_RESEARCH 41, SHORT_RESEARCH 21, WATCH 149, INSUFFICIENT 6. These are unverified heuristic observations, not executable signals. News/critic evidence not direction-confirming; fresh quotes and instrument checks, selection and accounting pending. Experimental cash 100000 RUB, zero fills. Main unchanged. No additional Finam screener calls.

## Experimental holding policy — user approved 2026-12-21
Remove mandatory 12+ month holding horizon for the experimental portfolio. Holding duration is dynamic; reassess on new financial disclosures, material news, macro changes, valuation changes and competing opportunities. Forecast horizons remain analytical inputs, not forced exit dates. No automatic exit solely because of elapsed time. Account for transaction costs and avoid unnecessary turnover. This is a research policy decision, not yet implemented in position accounting. Strict existing paper engine and main unchanged.

## Out-of-session policy — user approved
News analysis 24/7, independent of exchange sessions. Persist research intentions for open/close/resize; deduplicate by issuer and evidence revision; supersede on material new evidence. On next eligible session re-evaluate hypothesis, quote freshness, gap, spread, liquidity and instrument permissions; cancel stale or invalid intentions rather than blindly executing. Paper-only; no broker orders. Queue implementation and 24/7 scheduling pending. CI 50881735108 success: 62/62 candidate quotes, 43 fresh two-sided at capture, zero fills.
