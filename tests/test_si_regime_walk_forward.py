from research.autonomous_agent.si_regime_walk_forward import select_for_regime


def _candidate(name, regime, sessions=60, pnl=1200, trades=8, dd=3000, after_best=500):
    return {
        "candidate_id": name,
        "strategy": "test_strategy",
        "exit": "atr_trailing_2x",
        "training": {
            "trade_count": trades,
            "max_drawdown_rub_per_contract": dd,
            "annualized_daily_sharpe": 0.5,
            "net_pnl_after_removing_largest_winning_trade_rub": after_best,
        },
        "by_regime": {
            regime: {"sessions": sessions, "net_pnl_rub_per_contract": pnl}
        },
    }


def test_selector_chooses_best_training_regime_candidate():
    rows = [
        _candidate("slower", "range_normal", pnl=900),
        _candidate("better", "range_normal", pnl=1800),
    ]
    result = select_for_regime(rows, "range_normal")
    assert result["decision"] == "selected"
    assert result["candidate_id"] == "better"


def test_selector_stays_flat_when_regime_sample_is_too_small():
    result = select_for_regime(
        [_candidate("sparse", "trending_up_normal", sessions=39)], "trending_up_normal"
    )
    assert result["decision"] == "no_selection"


def test_selector_stays_flat_when_largest_winner_explains_training_profit():
    result = select_for_regime(
        [_candidate("fragile", "range_normal", after_best=-1)], "range_normal"
    )
    assert result["decision"] == "no_selection"


def test_selector_stays_flat_when_training_drawdown_exceeds_budget():
    result = select_for_regime(
        [_candidate("risky", "range_normal", dd=12500.01)], "range_normal"
    )
    assert result["decision"] == "no_selection"
