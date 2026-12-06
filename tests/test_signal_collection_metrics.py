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



def test_cross_source_confirmation_matches_different_wording_without_merging_signals(tmp_path):
    from signal_hub.ledger import count_independent_sources

    ledger = Ledger(tmp_path / "signals.sqlite3")
    first = _signal("one", "telegram-a", "https://t.me/a/1")
    second = _signal("two", "tradingview", "https://tradingview.com/idea/2")
    first["raw_text"] = "SBER LONG покупка от текущих"
    second["raw_text"] = "Сбербанк: открываем лонг"
    second["published_at"] = "2026-12-05T10:08:00+00:00"
    ledger.save_signal(first)
    ledger.save_signal(second)

    assert count_independent_sources(ledger.db, "one") == 2
    assert count_independent_sources(ledger.db, "two") == 2
    assert ledger.db.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == 2
    ledger.close()


def test_cross_source_confirmation_rejects_opposite_direction_and_old_posts(tmp_path):
    from signal_hub.ledger import count_independent_sources

    ledger = Ledger(tmp_path / "signals.sqlite3")
    first = _signal("one", "telegram-a", "https://t.me/a/1")
    opposite = _signal("two", "telegram-b", "https://t.me/b/2")
    opposite["direction"] = "SHORT"
    late = _signal("three", "tradingview", "https://tradingview.com/idea/3")
    late["published_at"] = "2026-12-05T10:11:00+00:00"
    ledger.save_signal(first)
    ledger.save_signal(opposite)
    ledger.save_signal(late)

    assert count_independent_sources(ledger.db, "one") == 1
    ledger.close()


def test_cross_source_confirmation_requires_compatible_horizon_and_timeframe(tmp_path):
    from signal_hub.ledger import count_independent_sources

    ledger = Ledger(tmp_path / "signals.sqlite3")
    first = _signal("one", "telegram-a", "https://t.me/a/1")
    second = _signal("two", "telegram-b", "https://t.me/b/2")
    second["horizon"] = "long"
    ledger.save_signal(first)
    ledger.save_signal(second)

    assert count_independent_sources(ledger.db, "one") == 1
    ledger.close()


def test_duplicate_observation_breakdown_separates_repeats_and_confirmations():
    from signal_hub.fast_collector import _duplicate_observation_breakdown

    counts = _duplicate_observation_breakdown(
        duplicate_candidates=413,
        repeat_observations=400,
        cross_source_confirmations=10,
    )

    assert counts == {
        "total_duplicate_observations": 413,
        "same_source_same_page_repeats": 400,
        "cross_source_confirmations": 10,
        "other_duplicate_observations": 3,
    }


def test_duplicate_observation_breakdown_does_not_create_negative_other_count():
    from signal_hub.fast_collector import _duplicate_observation_breakdown

    counts = _duplicate_observation_breakdown(
        duplicate_candidates=5,
        repeat_observations=4,
        cross_source_confirmations=4,
    )

    assert counts["total_duplicate_observations"] == 5
    assert counts["other_duplicate_observations"] == 0
