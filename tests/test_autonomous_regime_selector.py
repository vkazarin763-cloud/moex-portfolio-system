from research.autonomous_agent.regime_selector import classify_market_regimes
from research.autonomous_agent.strategy_batch import select_research_candidates


def _rows(count=130):
    values = []
    price = 100.0
    for i in range(count):
        price *= 1.001 if i % 2 else 1.0005
        values.append({"date": f"session-{i}", "adjusted_close": price})
    return values


def test_regimes_are_causal_to_future_rows():
    rows = _rows()
    assert classify_market_regimes(rows)[:100] == classify_market_regimes(rows[:100])


def test_warmup_and_two_axes_are_present():
    labels = classify_market_regimes(_rows())
    assert all(x["composite_regime"] == "insufficient_history" for x in labels[:80])
    assert labels[80]["trend_state"] in {"trending_up", "trending_down", "range"}
    assert labels[80]["volatility_state"] in {"high", "normal", "low"}


def test_invalid_prices_are_rejected():
    rows = _rows()
    rows[10]["adjusted_close"] = 0
    try:
        classify_market_regimes(rows)
    except ValueError as exc:
        assert "finite and positive" in str(exc)
    else:
        raise AssertionError("invalid close should be rejected")


def test_selector_refuses_small_samples_and_selects_positive_net_candidate():
    small = {"trend_20": {"range_normal": {"sessions": 12, "active_sessions": 10, "net_pnl_rub_per_contract": 100}}}
    assert select_research_candidates(small)["range_normal"]["decision"] == "no_selection"
    enough = {"trend_20": {"range_normal": {"sessions": 80, "active_sessions": 30, "net_pnl_rub_per_contract": 200}},
              "breakout_20": {"range_normal": {"sessions": 80, "active_sessions": 30, "net_pnl_rub_per_contract": 500}}}
    assert select_research_candidates(enough)["range_normal"]["strategy"] == "breakout_20"
