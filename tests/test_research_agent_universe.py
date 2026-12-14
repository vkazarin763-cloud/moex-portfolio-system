from research_agents.graph import _select_top_futures
from research_agents.universe import classify_asset


def test_finam_equities_plural_are_classified_as_stocks():
    assert classify_asset({"mic": "MISX", "type": "equities"}) == "stock"


def test_equity_funds_remain_excluded():
    assert classify_asset({"mic": "MISX", "type": "funds"}) is None


def test_misx_bonds_remain_excluded():
    assert classify_asset({"mic": "MISX", "type": "bonds"}) is None


def test_futures_classification_is_unchanged():
    assert classify_asset({"mic": "RTSX", "type": "futures"}) == "future"


def test_futures_are_ranked_by_exchange_turnover_and_limited():
    instruments = [
        {"symbol": f"{ticker}@RTSX", "instrument_type": "future"}
        for ticker in ("LOW", "HIGH", "MID")
    ]
    activity = {
        "LOW@RTSX": {"turnover_rub": 100, "trades": 1000, "open_interest": 100},
        "HIGH@RTSX": {"turnover_rub": 900, "trades": 10, "open_interest": 100},
        "MID@RTSX": {"turnover_rub": 500, "trades": 500, "open_interest": 100},
    }
    selected = _select_top_futures(instruments, activity, limit=2)
    assert [item["symbol"] for item in selected] == ["HIGH@RTSX", "MID@RTSX"]
    assert selected[0]["moex_activity"]["turnover_rub"] == 900


def test_futures_without_positive_exchange_activity_are_excluded():
    instruments = [{"symbol": "QUIET@RTSX", "instrument_type": "future"}]
    assert _select_top_futures(instruments, {}, limit=20) == []


def test_unknown_futures_from_exchange_are_not_added_if_finam_does_not_match():
    instruments = [{"symbol": "KNOWN@RTSX", "instrument_type": "future"}]
    activity = {
        "UNKNOWN@RTSX": {"turnover_rub": 1000, "trades": 10, "open_interest": 10}
    }
    assert _select_top_futures(instruments, activity, limit=20) == []
