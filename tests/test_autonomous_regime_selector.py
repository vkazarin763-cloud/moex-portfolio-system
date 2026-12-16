from research.autonomous_agent.regime_selector import classify_market_regimes


def _rows(count=110):
    return [{"date": f"2026-01-{(i % 28) + 1:02d}", "adjusted_close": 100 + i * 0.1}
            for i in range(count)]


def test_regime_labels_are_causal_to_future_rows():
    rows = _rows()
    full = classify_market_regimes(rows)
    prefix = classify_market_regimes(rows[:95])
    assert full[:95] == prefix


def test_early_rows_are_not_guessed():
    labels = classify_market_regimes(_rows())
    assert all(item["regime"] == "insufficient_history" for item in labels[:80])
    assert labels[80]["regime"] != "insufficient_history"


def test_invalid_prices_are_rejected():
    rows = _rows()
    rows[10]["adjusted_close"] = 0
    try:
        classify_market_regimes(rows)
    except ValueError as exc:
        assert "finite and positive" in str(exc)
    else:
        raise AssertionError("invalid close should be rejected")
