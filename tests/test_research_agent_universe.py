from research_agents.universe import classify_asset


def test_finam_equities_plural_are_classified_as_stocks():
    assert classify_asset({"mic": "MISX", "type": "equities"}) == "stock"


def test_equity_funds_remain_excluded():
    assert classify_asset({"mic": "MISX", "type": "funds"}) is None


def test_misx_bonds_remain_excluded():
    assert classify_asset({"mic": "MISX", "type": "bonds"}) is None


def test_futures_classification_is_unchanged():
    assert classify_asset({"mic": "RTSX", "type": "futures"}) == "future"
