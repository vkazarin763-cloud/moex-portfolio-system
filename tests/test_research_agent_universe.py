from research_agents.universe import classify_asset, select_top_futures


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
        "LOW": {"turnover_rub": 100, "trades": 1000, "open_interest": 100},
        "HIGH": {"turnover_rub": 900, "trades": 10, "open_interest": 100},
        "MID": {"turnover_rub": 500, "trades": 500, "open_interest": 100},
    }
    selected = select_top_futures(instruments, activity, limit=2)
    assert [item["symbol"] for item in selected] == ["HIGH", "MID"]
    assert selected[0]["moex_activity"]["turnover_rub"] == 900


def test_futures_without_positive_exchange_activity_are_excluded():
    instruments = [{"symbol": "QUIET", "instrument_type": "future"}]
    assert select_top_futures(instruments, {}, limit=20) == []


def test_unknown_futures_from_exchange_are_not_added_if_finam_does_not_match():
    instruments = [{"symbol": "KNOWN", "instrument_type": "future"}]
    activity = {
        "UNKNOWN": {"turnover_rub": 1000, "trades": 10, "open_interest": 10}
    }
    assert select_top_futures(instruments, activity, limit=20) == []


def test_listing_metadata_tries_official_fallback_endpoints(monkeypatch):
    from research_agents import graph

    calls = []

    def fake_request(urls, block_name, params, timeout=15):
        endpoint = urls[0]
        calls.append(endpoint)
        if "boards/TQBR" not in endpoint:
            raise RuntimeError("simulated ISS endpoint outage")
        return {
            "columns": ["SECID", "LISTLEVEL"],
            "data": [["SBER", 1], ["GAZP", 2], ["TEST3", 3]],
        }, endpoint

    monkeypatch.setattr(graph, "_request_moex_table", fake_request)
    levels, diagnostics = graph._load_moex_listing_levels()

    assert levels == {"SBER": 1, "GAZP": 2, "TEST3": 3}
    assert diagnostics["status"] == "loaded"
    assert diagnostics["schema_validated"] is True
    assert "boards/TQBR" in diagnostics["source_url"]
    assert len(calls) >= 3


def test_listing_metadata_rejects_fallback_without_listing_level_schema(monkeypatch):
    from research_agents import graph

    def fake_request(urls, block_name, params, timeout=15):
        return {
            "columns": ["SECID", "SHORTNAME"],
            "data": [["SBER", "Sberbank"]],
        }, urls[0]

    monkeypatch.setattr(graph, "_request_moex_table", fake_request)
    levels, diagnostics = graph._load_moex_listing_levels()

    assert levels == {}
    assert diagnostics["status"] == "unavailable"
    assert diagnostics["fallback"] == "fail_closed_no_shares_without_confirmed_level_1_or_2"
