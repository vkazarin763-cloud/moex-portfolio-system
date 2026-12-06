from signal_hub.ledger import Ledger


def _signal(signal_id, source, source_url):
    return {
        "signal_id": signal_id,
        "source": source,
        "source_url": source_url,
        "author": "tester",
        "published_at": "2026-12-05T10:00:00+00:00",
        "collected_at": "2026-12-05T10:05:00+00:00",
        "instrument": "SBER@MISX",
        "direction": "LONG",
        "horizon": "intraday",
        "timeframe": "H1",
        "entry_text": None,
        "entry_price": None,
        "stop_price": None,
        "target_prices": [],
        "raw_text": "SBER LONG entry signal target 300",
        "completeness": "incomplete",
        "parse_notes": [],
    }


def test_new_signal_is_counted_once_and_repeat_is_tracked(tmp_path):
    ledger = Ledger(tmp_path / "signals.sqlite3")
    first = ledger.save_signal(_signal("one", "telegram-a", "https://t.me/a/1"))
    second = ledger.save_signal(_signal("two", "telegram-a", "https://t.me/a/1"))

    assert first["status"] == "new"
    assert first["distinct_sources"] == 1
    assert second["status"] == "duplicate"
    assert second["observation_repeat"] is True
    assert second["distinct_sources"] == 1
    ledger.close()


def test_same_signal_from_another_source_is_cross_source_confirmation(tmp_path):
    ledger = Ledger(tmp_path / "signals.sqlite3")
    first = ledger.save_signal(_signal("one", "telegram-a", "https://t.me/a/1"))
    second = ledger.save_signal(_signal("two", "telegram-b", "https://t.me/b/9"))

    assert first["status"] == "new"
    assert second["status"] == "duplicate"
    assert second["observation_repeat"] is False
    assert second["distinct_sources"] == 2
    assert second["cross_source_confirmed"] is True
    ledger.close()


def test_futures_only_telegram_pages_are_not_polled_as_stock_sources():
    from signal_hub.sources import PUBLIC_SOURCES

    futures = set(PUBLIC_SOURCES["telegram-futures"])
    stocks = set(PUBLIC_SOURCES["telegram-signals-moex"])
    assert "https://t.me/s/ng_moex" in futures
    assert "https://t.me/s/futures_signal_intraday_trading" in futures
    assert not (futures & stocks)
