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
