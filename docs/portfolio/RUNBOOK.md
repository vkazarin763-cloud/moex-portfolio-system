# Эксплуатация виртуального портфеля
Запускать из корня ветки portfolio/autonomous-paper-v1 под Python 3.12 с requests и openpyxl. Использовать только секреты окружения GitHub. Не копировать в логи ответы с данными счёта или текстами новостей.

## Контроль
```bash
python -m unittest discover -s portfolio_engine/tests
python -m unittest discover -s portfolio_engine/fundamentals -t .
python -m unittest discover -s tests
python -m portfolio_engine.paper.market
python -m portfolio_engine.paper.run monitor
```

market записывает observation.json. В Actions перед этим выполняется bash portfolio_engine/paper/public_ca.sh, путь к пакету передаётся только нужным шагам. Для monitor нужна успешная выборка и SUPABASE_SERVICE_ROLE_KEY. Снимок старше 120 секунд отклоняется. Для диагностики Finam использовать python -m portfolio_engine.paper.broker с FINAM_API_SECRET. Проверять счёт только с отдельным PORTFOLIO_READONLY_ACCOUNT и токеном readonly. Команда не размещает заявки.

Режим news загружает 72 часа Finam, максимум 15 страниц по 100 событий. Связанные тикеры блокируются на проверку. На запуск разрешена одна новая классификация по хешу, Groq с ограниченным повтором, затем GigaChat. Модерация прекращает обработку. Сохраняются метки, без текстов. Проверить vars GROQ_MODEL, GIGACHAT_MODEL, GIGACHAT_SCOPE и существующие секреты GROQ_API_KEY, GIGACHAT_CREDENTIALS. Для резерва задаётся PAPER_GIGA_CA. При отсутствии провайдеров остаётся запрет по новостям. Наличие меток не показывает правильность интерпретации.

Режим research повторно читает первичные документы и пять индексов раскрытия. save-research соединяет результат с историческими парами из существующего реестра через SUPABASE_URL и ключ сервиса. Не заменять новой датой загрузки дату публикации. Проверять changed и статус каждого адаптера. Последний результат перезаписывается в новой ревизии выделенной строки.

## Условия первой виртуальной сделки
Слот verified изначально пуст. Не заполнять вручную фиктивными разрешениями. Контракт для будущего проверенного поставщика задан в strategy.evaluate и book.cycle. Нужны research_revision, rows по тикерам, costs с broker_bps, exchange_bps, slip_bps и подтверждённые dividends с уникальными идентификаторами. Денежные значения в рублях, ставки долями, объёмы в штуках, время с часовым поясом. Нужны два сопоставимых набора CFO, CAPEX, FCF и согласованная база акций, подтверждённая оценка через 12 месяцев и прогноз выплаты. Признаки доступности и глубины должны поступать от брокера. Без поставщика этих данных допустимы только наблюдения. При сплите или ином неподдерживаемом событии установить блокировку до ручной сверки. Комиссии и заём по реальному тарифу ещё не подтверждены.

Первый пригодный срез инициализирует виртуальный капитал 1 000 000 ₽. Это настройка симуляции. Минимальный дневной оборот 10 млн ₽ и максимальный спред 0,5% выбраны для пилота. Модель не восстанавливает очередь заявок. Сравнение MCFTR учитывает дату последнего значения до четырёх суток, проверять synchronous. Отсутствие свежих цен запрещает переоценку открытой позиции.

## Восстановление
Проверить ревизии и место без выгрузки содержимого.
```sql
select slot, revision, updated_at, octet_length(payload::text) as bytes,
       pg_size_pretty(pg_database_size(current_database())) as database_size
from public.lt_paper_v1;
```
После таймаута сверить book.last, fills и ревизию, затем брать новый снимок. Книга и монитор обновляются раздельно, при расхождении первична книга. До 400 КиБ на слот подготовить архивирование в новой таблице. Проверять квоты GitHub Actions и Supabase в панели тарифа. Для остановки отключать только Long-term MOEX virtual portfolio. Не сбрасывать существующие данные.

## Денежные потоки в рабочей ветке
Проверка по сохранённым данным не требует API или Finam. Команды выполнять из корня ветки portfolio/autonomous-paper-v1.
```bash
python -m portfolio_engine.cashflows.ledger --output /tmp/ledger.json
python -m portfolio_engine.cashflows.export /tmp/ledger.json /tmp/flows
python -m unittest portfolio_engine.tests.test_cashflows
```
Для получения новых открытых данных требуется Python 3.12, requests и для Parquet pyarrow (проверено 26.0.1). Полные файлы хранить вне Git. При первом запуске нужно около 1,1 ГБ свободного места для кеша.
```bash
python -m portfolio_engine.cashflows.rfsd --latest --cache /tmp/lt-rfsd --output /tmp/new-projection.json
python -m portfolio_engine.cashflows.refresh --offset 0 --limit 3 --output /tmp/new-forms.json
```
Использовать новые имена файлов для каждой выгрузки. Без --latest используются закреплённые версии. При недоступности сети оставить предыдущий снимок. Для ГИР БО выбирать следующую группу через offset, максимум 20 за запуск, с паузой и остановкой при сетевых ошибках или отказе HTTP. Проверять ошибки и пропуски перед дальнейшим чтением. Не повторять запросы к закрытым PDF. Не обходить ограничения подписки. При новом годе или новой редакции сверить единицы, состав и происхождение форм, затем подготовить новую согласованную пару проекции и сверки. Команда ledger работает только с прежним проверенным срезом, новые файлы находятся в очереди на проверку.

Ветка запускает проверку при изменении модуля. Метка [verify-gir] в сообщении коммита дополнительно сверяет исходный архив Actions, пока он доступен. Метка [refresh-gir] выполняет ограниченный сетевой контроль. Без этих меток проверка опирается на кеш. Регулярный график в main закреплён на 7c315177 и не импортирует новый модуль.

### Годовые документы без секретов
Нужны Python 3.12, requests, openpyxl и pdftotext из poppler-utils. Запустить из корня ветки пилота.

```bash
python -m portfolio_engine.cashflows.annual --weekly --cache /tmp/lt-week --output annual-week.json
python -m portfolio_engine.cashflows.annual --year 2025 --cache /tmp/lt-week --output check.json RUAL MTSS
```

Использовать отдельный каталог для каждой новой ревизии. Ключ кеша — URL, проверяется SHA-256. С --offline сеть отключена, пропуск файла фиксируется как cache miss. Для повтора контрольного состава взять уникальные ticker из docs/portfolio/data/annual.json. Без оригинального кеша новые версии сайтов могут дать другие результаты. Публичный сбор ограничен 40 тикерами, при 401/403/429 хост отключается до конца запуска. За неделю выбираются пять групп, до мая используется позапрошлый год, с мая предыдущий. При 217 группах обход занимает 44 недели. Годовой снимок недостаточен для оперативного обновления после публикаций. Проверять blocked, cfo_vs_pdf, rfsd и количество записей в артефакте. При сбое возможен частичный отчёт. Не переносить в verified.

### Первичное наполнение в ветке пилота
Из корня проекта с requests, openpyxl и poppler-utils. Использовать новое имя файла вывода. При прерывании повторить с тем же кешем и новым файлом. Для регулярной выборки работает прежний --weekly в main. Кеш на облачном runner временный.

```bash
python -m portfolio_engine.cashflows.bootstrap --year 2025 --cache /tmp/lt-disclosure --output inventory.jsonl
python -m portfolio_engine.cashflows.review /tmp/lt-disclosure > review.jsonl
OMP_THREAD_LIMIT=1 python -m portfolio_engine.cashflows.scans --model /tmp --cache /tmp/lt-disclosure GAZP X5 > clues.jsonl
```

Первый проход загружает таблицы по одному тикеру на группу. Для документов использовать annual с --year и списком до 40 тикеров. review и scans работают по снимку annual.json с его архивами в кеше. При смене исходных хешей требуется новый снимок. Для OCR нужны Tesseract и rus.traineddata из https://github.com/tesseract-ocr/tessdata_fast с хешем в scans.py. Обрабатываются первые 20 страниц с менее чем 101 символом. Проверять подсказки визуально.

### Очередь и 2026
Использовать Python 3.12, requests, openpyxl, libarchive-c==5.3 с libarchive, poppler-utils, timeout, unzip с поддержкой Deflate64. Для сверки OCR нужен rus.traineddata из предыдущего раздела. Из корня репозитория выполняются следующие команды при наличии соответствующего кеша.

```bash
cp docs/portfolio/data/queue.json progress.json
python -m portfolio_engine.cashflows.queue --offline --cache /tmp/lt-disclosure --state progress.json --limit 10
python -m portfolio_engine.cashflows.revisions
python -m portfolio_engine.cashflows.issuer_cache /tmp/lt-ir
python -m portfolio_engine.cashflows.interim /tmp/lt-ir
OMP_THREAD_LIMIT=1 python -m portfolio_engine.cashflows.ocr_check /tmp/lt-disclosure /tmp
```

Не копировать начальный снимок поверх рабочего прогресса. Без --offline разрешены запросы к открытым документам. Записи неизменны до добавления новых ключей или явного retry с attempts ниже трёх. Проверить новую версию таблицы, если изменилась контрольная сумма. Не публиковать raw. Допуск новых данных требует отдельной проверки.

Шаблон hourly-queue.yml вне .github/workflows. После согласования активировать только отдельный файл. На 53-й минуте часа до 10 документов, ограничение 9 минут для процесса. Восстановление по хешу инвентаря из Actions cache, затем исходная точка Git. Артефакты на 30 дней при наличии заданий. Кеш может быть вытеснен. При потере кеша восстановить более свежий progress.json из артефакта перед возвратом к исходной точке. Для нового инвентаря обновлять закреплённый SHA и переносить сохранённые результаты в seed. Пока очередь исчерпана, почасовой запуск не рекомендуется.

## Очередь v2 и запускатель v3 · 21 декабря 2026
Актуальный проект активации [369e7bb6](https://github.com/vkazarin763-cloud/moex-portfolio-system/compare/main...portfolio/launcher-financial-v3) заменяет прежнюю рекомендацию по шаблону hourly-queue.yml. Не включать оба. Единственный новый файл .github/workflows/lt-financial-queue.yml, пилот закреплён на b5c76321. Отдельное разрешение владельца нужно перед переносом в main. Работа по выходным включена. Старое еженедельное расписание не меняется. git checkout состояния использует portfolio/financial-state-v2. Ветка не должна сливаться в main.

При активации проверить Actions permissions (contents:write только у задания persist), ограничения ветки состояния и остаток бесплатных минут. Не включать платные перерасходы. Пустая проверка всё равно занимает время runner, до 744 запусков за 31 день плюс persist для изменившихся результатов. Не утверждать, что квоты хватит без проверки плана и расхода остальных заданий. После активации выполнить dispatch, проверить два задания, сравнить SHA ветки состояния и число записей. Секреты брокера, Supabase и Telegram этому workflow не передаются.

Каждый час в :53 UTC лёгкий preflight проверяет состояние без внешних пакетов. За один проход до 10 PDF с отсечкой начала нового задания через 420 с, до трёх попыток для повторяемых ошибок. Отдельная ротация до 10 устаревших квартальных карточек через 14 дней после предыдущей проверки. Фильтр карточек ограничен 2026 годом. Пустая очередь и свежие карточки исключают установку зависимостей и OCR. После потери кеша не сбрасывать progress.json. При сбое до успешного push возможна повторная обработка несохранённого остатка пакета. Использовать последний успешный git commit либо сверенный артефакт с идентичной базой (7 дней). Не использовать force push. Блокировки до рестарта снимаются только после проверки причины.

Для локальной диагностики клонировать отдельно ветку состояния и из каталога пилота вызвать
```bash
python3 -S -m portfolio_engine.cashflows.preflight ../lt-state/progress.json
```
Для рабочего прогона без одновременного запуска GitHub использовать OMP_THREAD_LIMIT=1 и python -m portfolio_engine.cashflows.hourly ../lt-state/progress.json /tmp/lt-disclosure. Учитывать, что сырой кеш не сохраняется в Git. Изменения разрешений торговли не входят в активацию.

## После активации 369e7bb6
Проверка очереди из корня пилота с актуальной копией ветки состояния выполняется командой python3 -S -m portfolio_engine.cashflows.preflight ../lt-state/progress.json. При work=false тяжёлая обработка пропускается. Для сокращения пустых запусков после исчерпания исходных заданий подготовлен [16a33c2d](https://github.com/vkazarin763-cloud/moex-portfolio-system/compare/main...portfolio/queue-maintenance-v1). Меняет только cron на 03:53 и 15:53 UTC ежедневно. Два запуска дают до 20 проверок карточек в день при 217 группах и интервале обновления 14 дней. До переноса получить отдельное согласование, сверить актуальный main и отсутствие незавершённых исходных заданий. Автоматического изменения cron в разрешённой версии нет.

## Единый исследовательский цикл
Рабочая ветка portfolio/research-cycle-v1 от d050781b. Из корня репозитория в окружении Python 3.12 c requests и openpyxl получить актуальную копию ветки состояния. Не смешивать её с рабочим деревом модели.

```bash
git fetch origin portfolio/financial-state-v2
git show FETCH_HEAD:progress.json > /tmp/portfolio-progress.json
git rev-parse FETCH_HEAD
python -m portfolio_engine.fundamentals.portfolio_readiness --state /tmp/portfolio-progress.json --output /tmp/portfolio-readiness.json
```

Допустим аргумент --market с путём к current_market_cycle.json из успешного запуска portfolio-research-scheduled.yml. Без аргумента используется датированный снимок. После 24 часов макроконтекст исключается. При несовпадении источника, ИНН или состава групп следует проверить новый снимок до возобновления расчётов. Перед повторным использованием отчёта убедиться в доверенном происхождении файла. Результат записывается атомарно. В нём нет книги, токенов, команд брокеру или сырых новостей.

В GitHub Actions задание linked в portfolio-readiness.yml берёт финансовую ветку и последний успешный рыночный артефакт main. Работает на push соответствующих путей исследовательской ветки. Задержка расписания не меняет момент наблюдения. Кеш аналитики хранится отдельно от первичных данных. Снимок и SHA состояния доступны 30 дней в linked-readiness. При исчезновении артефакта можно провести офлайн-проверку по сохранённым данным. Перенос в main и новое расписание не выполнялись.

## Сверка нормализованных документов и годовые сценарии
Из корня проекта требуется Python, pdftotext и зависимости cashflows. Первый аргумент — progress.json ветки состояния. Кеш disclosure остаётся локальным. Обновить readiness с текущим реестром, если появились новые записи. Для проверки только новых документов можно передать копию readiness с отбором documents по archive_status=pending и объединить выход по ключу документа после проверки. Ниже полное восстановление при потере индекса.

```bash
python -c 'from portfolio_engine.fundamentals.integrated_issuer_research import audit_archive; print(audit_archive("../lt-state/progress.json","docs/portfolio/data/readiness.json","/tmp/lt-disclosure","/tmp/audit.json"))'
```

Сверить список документов и статусы с data/archive-audit.json перед заменой. Функция работает без сети. При отсутствии байтов восстановить файл по source.url через disclosure.Cache и проверить SHA-256. Не назначать статус вручную. После сохранения индекса выполнить

```bash
python -m portfolio_engine.fundamentals.portfolio_readiness --state ../lt-state/progress.json --output docs/portfolio/data/readiness.json
```

Проверить counts.replayed_documents, verified_scope_issuers и projected_issuers отдельно. Путь до сценариев — issuers[ИНН].analysis.projection. Исходные файлы в sources находятся в portfolio_engine/fundamentals или portfolio_engine/data. Для RTKM ссылка на книгу и строки хранятся в analysis.forecast. Исходные PDF связаны по annual_pdf с documents той же группы. При смене документа статус pending сохраняется до новой сверки. Планировщик не получает локальный архив автоматически.
