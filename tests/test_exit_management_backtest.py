import pytest

from research.autonomous_agent.exit_management_backtest import stop_fill


def test_long_stop_fills_at_open_after_gap_down():
    fill = stop_fill(1, 100.0, {"open": 95.0, "high": 103.0, "low": 94.0, "close": 98.0})
    assert fill == (95.0, "gap_at_open")


def test_long_stop_fills_at_stop_when_intraday_low_touches():
    fill = stop_fill(1, 100.0, {"open": 102.0, "high": 105.0, "low": 99.0, "close": 103.0})
    assert fill == (100.0, "intraday_stop")


def test_short_stop_fills_at_open_after_gap_up():
    fill = stop_fill(-1, 110.0, {"open": 115.0, "high": 116.0, "low": 108.0, "close": 112.0})
    assert fill == (115.0, "gap_at_open")


def test_short_stop_fills_at_stop_when_intraday_high_touches():
    fill = stop_fill(-1, 110.0, {"open": 108.0, "high": 111.0, "low": 105.0, "close": 107.0})
    assert fill == (110.0, "intraday_stop")


def test_stop_not_triggered_when_bar_stays_clear():
    assert stop_fill(1, 100.0, {"open": 102.0, "high": 105.0, "low": 101.0, "close": 103.0}) is None
    assert stop_fill(-1, 110.0, {"open": 108.0, "high": 109.0, "low": 105.0, "close": 107.0}) is None


from research.autonomous_agent.exit_management_backtest import instrument_settings


def test_exit_experiment_uses_instrument_specific_tick_values():
    assert instrument_settings("mix") == ("MIX index futures", 25.0)
    assert instrument_settings("sberf") == ("SBRF Sberbank futures", 1.0)
    assert instrument_settings("si")[0] == "Si quarterly futures"


def test_exit_experiment_rejects_unknown_instrument():
    import pytest
    with pytest.raises(ValueError, match="unsupported instrument"):
        instrument_settings("unknown")
