"""Produce a concise CI summary without external calls or market-data export."""
import json
import sys
from pathlib import Path
from statistics import median

SYMBOLS = ("VKCO@MISX", "SBER@MISX", "YDEX@MISX")


def make_report(lines):
    summary = None
    news_delays = []
    errors = 0
    codes = []
    for line in lines:
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("event")
        if kind == "observer_summary":
            summary = event
        elif kind == "news" and event.get("category") == "new_publication" and not event.get("deleted"):
            lag = event.get("publication_age_seconds")
            if isinstance(lag, (int, float)) and 0 <= lag < float("inf"):
                news_delays.append(lag)
        elif kind in {"error", "quote_stream_error", "catalyst_error"}:
            errors += 1
            if kind == "error" and str(event.get("code", "")).isidentifier():
                codes.append(event["code"][:64])
    out = ["# MOEX IMPULSE HUNTER — отчёт наблюдения", ""]
    if codes:
        out.append("Ошибки наблюдателя " + ", ".join(codes))
    if summary is None:
        return "\n".join(out + ["**Нет итогового отчёта.** Запуск не завершён или остановился до формирования статистики. Прибыльность не оценена.", ""])
    quotes = summary.get("quotes", {})
    symbols = tuple(quotes) or SYMBOLS
    paper = summary.get("paper", {})
    trades = paper.get("strategy", {})
    if trades:
        totals = trades["counts"]
        avg = trades["mean_net_pct"]
        out.extend(["## Виртуальная стратегия с подтверждением объёмом",
                    f"Входов {totals.get('entered',0)}, закрыто {trades['closed']}, "
                    f"с положительным результатом {trades['positive']}, без оценки {totals.get('censored',0)}.",
                    f"Среднее после затрат {avg:.3f}%" if avg is not None else "Среднее пока не измерено.",
                    "Комиссия 0,28% на продажу, проскальзывание 0,05% на сторону.",
                    "", "## Контрольное исследование по горизонтам"])
    counts = paper.get("counts", {})
    catalyst = summary.get("catalyst", {})
    streams = [summary.get(name, {}) for name in ("news_stream", "quote_stream")]
    book = summary.get("order_book_probe")
    if book is not None:
        streams.append(book.get("stream", {}))
    dedicated = summary.get("order_books", {})
    streams.extend(b.get("stream", {}) for b in dedicated.values())
    bad = errors or any(s.get("fatal_errors") or s.get("retry_limit") for s in streams) or catalyst.get("worker_errors") or catalyst.get("worker_alive")
    fresh_symbols = sum(quotes.get(s, {}).get("fresh_updates", 0) > 0 for s in symbols)
    measured = sum(h.get("measured", 0) for h in paper.get("horizons", {}).values())
    if bad:
        status = "Ошибки или незавершённая обработка; выводы ограничены."
    elif fresh_symbols == 0:
        status = "Свежих обновлений нет; пригодность потока в активные торги не подтверждена."
    elif fresh_symbols < len(symbols):
        status = "Свежие обновления только по части инструментов."
    elif measured == 0:
        status = "Свежие обновления есть; завершённых измерений доходности нет."
    else:
        status = "Есть завершённые гипотетические измерения; это не подтверждение прибыльности стратегии."
    out.extend(["**" + status + "**", "", "| Инструмент | Получено | Свежие обновления | Устаревшие |",
                "|---|---:|---:|---:|"])
    for s in symbols:
        q = quotes.get(s, {})
        out.append(f"| {s} | {q.get('quotes', 0)} | {q.get('fresh_updates', 0)} | {q.get('stale', 0)} |")
    state = summary.get("market_state", {})
    coverage = summary.get("volume_feature_coverage", {})
    out.extend(["", "| Инструмент | Свежие восстановленные книги | Доступен показатель объёма | Ускорение объёма x2 |", "|---|---:|---:|---:|"])
    for s in symbols:
        out.append(f"| {s} | {state.get(s, {}).get('usable_books', 0)} | {coverage.get(s, 0)} | {quotes.get(s, {}).get('volume_acceleration_samples', 0)} |")
    out.extend(["", "Объём: отношение скоростей прироста дневного счётчика в двух соседних окнах около 60 с; x2 — исследовательский признак, не фильтр входа. Пропуски не заполняются."])
    if dedicated:
        out.extend(["", "## Отдельные потоки стаканов", "| Инструмент | Кадров | Пригодных | Снимков | Ошибок/неоднозначностей | Запросов восстановления | Восстановлено |", "|---|---:|---:|---:|---:|---:|---:|"])
        for symbol, data in dedicated.items():
            b = data.get("counts", {})
            invalid = sum(b.get(k, 0) for k in ("invalid_frames", "invalid_snapshot", "delta_ambiguous_or_inconsistent", "hypotheses_disagree", "delta_time_rejected", "provider_errors"))
            out.append(f"| {symbol} | {b.get('frames', 0)} | {b.get('paper_eligible_frames', 0)} | {b.get('snapshots', 0)} | {invalid} | {data.get('stream', {}).get('resync_requests', 0)} | {b.get('resync_recovered', 0)} |")
        out.append("Виртуальные цены только из отдельных потоков; снимки не используются для входа. Пропуски не заменяются старыми ценами.")
    if book is not None:
        b = book.get("counts", {})
        out.extend(["", "## Независимый поток стакана (диагностика, не источник виртуальных цен)",
                    f"Инструмент: {book.get('symbol', '—')}; сообщений: {book.get('stream', {}).get('messages', 0)}; кадров: {b.get('frames', 0)}; снимков: {b.get('snapshots', 0)}.",
                    f"Свежих двусторонних кадров (гипотеза полного кадра): {b.get('fresh_two_sided_frame_hypothesis', 0)}; свежих восстановлений (гипотеза снимок+дельты): {b.get('fresh_reconstructed_hypothesis', 0)}.",
                    f"Неоднозначных дельт: {b.get('delta_ambiguous_or_inconsistent', 0)}; некорректных кадров: {b.get('invalid_frames', 0)}. Формат и пригодность для исполнения ещё не подтверждены."])
    out.extend(["", f"Новые публикации с измеренной задержкой: {len(news_delays)}.",
                f"Медиана задержки новых публикаций: {median(news_delays):.3f} с." if news_delays else "Задержка новых публикаций не измерена.",
                f"Ценовые кандидаты: {sum(summary.get('impulse_candidates', {}).values())}; независимые эпизоды: {counts.get('episodes', 0)}; виртуальные входы: {counts.get('entered', 0)}.",
                "", "| Горизонт | Измерено | Не измерено | Средняя доходность, % | Положительных, % |",
                "|---|---:|---:|---:|---:|"])
    def fmt(x):
        return "—" if x is None else f"{x:.3f}"
    for h in (60, 300, 900):
        row = paper.get("horizons", {}).get(str(h), {})
        out.append(f"| {h // 60} мин | {row.get('measured', 0)} | {row.get('unmeasured', 0)} | {fmt(row.get('mean_net_pct'))} | {fmt(row.get('positive_rate_pct'))} |")
    out.extend(["", f"Попытки вызова ИИ: {catalyst.get('provider_attempts', 0)}; ошибок событий: {errors}.",
                "", "Контрольные горизонты используют bid/ask с брокерской комиссией 0,28% на продажу. Не учитываются биржевые сборы, размер доступной ликвидности, доступность шорта, налоги и проскальзывание. Нет оценки пропусков по всему рынку. Пустой результат не равен нулевой прибыли.", ""])
    return "\n".join(out)


def self_test():
    assert "Нет итогового отчёта" in make_report(["not json"])
    stale = {"event": "observer_summary", "quotes": {"VKCO@MISX": {"quotes": 3, "stale": 3}}}
    assert "Свежих обновлений нет" in make_report([json.dumps(stale)])
    s = {"event": "observer_summary", "quotes": {k: {"fresh_updates": 1} for k in SYMBOLS},
         "paper": {"horizons": {"60": {"measured": 1, "mean_net_pct": 1.25, "positive_rate_pct": 100}}}}
    lines = [json.dumps({"event": "news", "category": "older_publication", "publication_age_seconds": 3000}),
             json.dumps({"event": "news", "category": "new_publication", "publication_age_seconds": 2}),
             json.dumps(s)]
    report = make_report(lines)
    assert "2.000 с." in report and "1.250" in report and "не подтверждение прибыльности" in report
    print("summary self-test OK (no network)")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        self_test()
    else:
        path = Path(sys.argv[1])
        if path.is_file():
            with path.open(encoding="utf-8") as stream:
                print(make_report(stream))
        else:
            print(make_report([]))
