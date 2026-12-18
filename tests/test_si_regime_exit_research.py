from research.autonomous_agent.si_regime_exit_research import _summary, TRAIN_SESSIONS, TEST_SESSIONS
from research.autonomous_agent.regime_selector import classify_market_regimes


def _rows(count=180):
    rows = []
    price = 100.0
    for i in range(count):
        price *= 1.002 if i % 3 else 0.999
        rows.append({"date": f"2026-{i:03d}", "adjusted_close": price})
    return rows


def test_regime_labels_do_not_change_when_future_rows_are_appended():
    rows = _rows()
    full = classify_market_regimes(rows)
    prefix = classify_market_regimes(rows[:140])
    assert full[:140] == prefix


def test_regime_report_uses_fixed_chronological_windows():
    assert TRAIN_SESSIONS == 252
    assert TEST_SESSIONS == 63


def test_regime_bucket_summary_reports_sample_size_and_net_pnl():
    result = _summary([10.0, -4.0, 2.0, -1.0])
    assert result["sessions"] == 4
    assert result["net_pnl_rub_per_contract"] == 7.0
    assert result["positive_session_pct"] == 50.0


def test_empty_regime_bucket_is_explicitly_empty():
    result = _summary([])
    assert result["sessions"] == 0
    assert result["net_pnl_rub_per_contract"] == 0.0
    assert result["positive_session_pct"] is None
