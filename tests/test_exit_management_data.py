import pytest

from research.autonomous_agent import exit_management_data as module


def test_wilder_atr_is_causal_and_uses_wilder_smoothing():
    bars = [
        {"high": 11.0 + i, "low": 9.0 + i, "close": 10.0 + i}
        for i in range(16)
    ]
    atr = module.wilder_atr(bars, period=3)
    assert atr[:2] == [None, None]
    assert atr[2] == pytest.approx(2.0)
    assert atr[3] == pytest.approx(2.0)
    changed_future = [dict(bar) for bar in bars]
    changed_future[-1]["high"] = 10000.0
    atr_changed = module.wilder_atr(changed_future, period=3)
    assert atr_changed[:-1] == atr[:-1]


def test_causal_ohlc_uses_only_previously_known_roll_adjustment(monkeypatch):
    days = [
        __import__("datetime").date(2026, 1, 5),
        __import__("datetime").date(2026, 1, 6),
        __import__("datetime").date(2026, 1, 7),
    ]
    rows = [
        {"contract_during_day": "OLD", "is_roll_date": False, "adjustment_after_close": 0.0},
        {"contract_during_day": "OLD", "is_roll_date": True, "adjustment_after_close": 100.0},
        {"contract_during_day": "NEW", "is_roll_date": False, "adjustment_after_close": 100.0},
    ]
    series = {
        "rows": rows,
        "dates": days,
        "indexes": {
            "OLD": {
                days[0]: {"open": 9, "high": 12, "low": 8, "close": 10},
                days[1]: {"open": 10, "high": 13, "low": 9, "close": 11},
            },
            "NEW": {
                days[2]: {"open": 110, "high": 113, "low": 109, "close": 111},
            },
        },
    }
    monkeypatch.setattr(module, "audit_roll_calendar", lambda *args, **kwargs: {})
    monkeypatch.setattr(module, "build_causal_series", lambda *args, **kwargs: series)

    bars = module.build_causal_ohlc({"contracts": [], "daily_bars": {}})
    assert bars[0]["close"] == 10
    # Roll-day OHLC is outgoing OLD and does not receive the new offset yet.
    assert bars[1]["secid"] == "OLD"
    assert bars[1]["close"] == 11
    # The next session uses NEW with the offset known after the roll close.
    assert bars[2]["secid"] == "NEW"
    assert bars[2]["close"] == 211
    assert bars[2]["causal_adjustment_known_before_session"] == 100


def test_causal_ohlc_rejects_invalid_geometry(monkeypatch):
    day = __import__("datetime").date(2026, 1, 5)
    series = {
        "rows": [{"contract_during_day": "BAD", "is_roll_date": False, "adjustment_after_close": 0}],
        "dates": [day],
        "indexes": {"BAD": {day: {"open": 10, "high": 9, "low": 8, "close": 10}}},
    }
    monkeypatch.setattr(module, "audit_roll_calendar", lambda *args, **kwargs: {})
    monkeypatch.setattr(module, "build_causal_series", lambda *args, **kwargs: series)
    with pytest.raises(ValueError, match="invalid OHLC geometry"):
        module.build_causal_ohlc({"contracts": [], "daily_bars": {}})
