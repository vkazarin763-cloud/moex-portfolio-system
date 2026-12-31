# Интеграционный патч, не переносить в main без завершения подключения

В этой ветке source_gate выполняет только локальную проверку. При отсутствии
независимых данных даёт CLOSED/UNKNOWN и candidate=false, linked пропускается
целиком, включая summary и обновление книги. Зелёный gate не означает готовность.
Это замена старого выбора success и tail -1 только для ревью. Расписание
portfolio-research-scheduled.yml и закреплённые ревизии не менялись.

    python3 -B jan4_preflight/upstream.py
    python3 -B -m unittest discover -s jan4_preflight -v

Тот же preflight(now, calendar, capture) принимает отдельный проверенный
календарь TQBR и функцию чтения сохранённого экспорта (bundle, bytes ZIP).
Точная проекция полей в test_upstream.py. Нужен доверенный экспортёр GitHub
GET actions/workflows/portfolio-research-scheduled.yml/runs?branch=main без
status с полным списком страниц, max run_number, только completed success
attempt 1. До скачивания исключать активные и неуспешные. GET actions/runs/{id}/artifacts
для того же ID, ровно один current-market-cycle, GET actions/artifacts/{id}/zip.
Не исполнять архив. Отдельно закрепить checkout SHA по workflow конкретного head,
четыре source_pins и множества issuer_keys/news_keys из проверенных входов,
required_start UTC по политике окна. Не выводить их из проверяемого ZIP.
Без доверенного экспортёра локальные совпадения не аутентифицируют данные.

По журналу 52725225238 в 20:46 UTC 30 декабря указаны 217 строк, пять
complete и complete_within_limited_source_scope. Пересчётов 0, есть
preliminary_visual_review_pending и preliminary_unit_review_pending.
52890273132 использовал 18274734841 в 02:58 UTC 31 декабря. Возраст уже
свыше 6 ч. Время лога не заменяет observed_at. Реальный ZIP не изучался.
Полнота в ограниченных рамках допускает только исследование. Не подтверждает
актуальность отдельных периодов, финансовые величины или отсутствие новостей.

До активации необходимы передача именно проверенных байтов без повторного
выбора, независимый календарь, приватный writer, бюджет и отдельные доказательства
кандидатов. Проверка наличия файла в linked сама по себе недостаточна.
Не переключать candidate на true. Маркер rehearsal один за день несовместим
с четырьмя слотами. Следующий этап — постоянный CAS по session_id + 07:30,
11:30,16:30,21:30 МСК и отдельный summary по дню. Hosted FS не общий.
