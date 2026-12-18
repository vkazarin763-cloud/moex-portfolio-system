from research.autonomous_agent.si_regime_risk_off_gate import regime_gate


def _stats(trades=8, dd=3000):
    return {"trade_count": trades, "max_drawdown_rub_per_contract": dd}


def test_gate_allows_regime_with_sufficient_positive_robust_history():
    daily = [10.0] * 50
    result = regime_gate(_stats(), daily, ["range_normal"] * 50)
    assert result["range_normal"]["decision"] == "allow"
    assert result["range_normal"]["after_removing_largest_positive_session_rub"] > 0


def test_gate_blocks_regime_with_insufficient_history():
    result = regime_gate(_stats(), [10.0] * 39, ["range_normal"] * 39)
    assert result["range_normal"]["decision"] == "block"
    assert "insufficient_regime_sessions" in result["range_normal"]["reasons"]


def test_gate_blocks_negative_regime_even_if_other_regime_is_positive():
    daily = [10.0] * 45 + [-10.0] * 45
    labels = ["range_normal"] * 45 + ["trending_down_normal"] * 45
    result = regime_gate(_stats(), daily, labels)
    assert result["range_normal"]["decision"] == "block"
    assert result["trending_down_normal"]["decision"] == "block"


def test_gate_blocks_when_profit_depends_on_one_positive_session():
    daily = [1000.0] + [-1.0] * 39
    result = regime_gate(_stats(), daily, ["range_normal"] * 40)
    assert result["range_normal"]["decision"] == "block"
    assert "regime_profit_depends_on_largest_positive_session" in result["range_normal"]["reasons"]


def test_gate_blocks_when_training_drawdown_exceeds_budget():
    result = regime_gate(_stats(dd=12500.01), [10.0] * 50, ["range_normal"] * 50)
    assert result["range_normal"]["decision"] == "block"
    assert "training_drawdown_over_budget" in result["range_normal"]["reasons"]


def test_gate_blocks_when_training_trade_count_is_too_small():
    result = regime_gate(_stats(trades=4), [10.0] * 50, ["range_normal"] * 50)
    assert result["range_normal"]["decision"] == "block"
