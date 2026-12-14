import importlib.util
import unittest

if importlib.util.find_spec("langgraph") is None:
    raise unittest.SkipTest("LangGraph is installed only in the isolated scanner environment")

from unittest.mock import patch

from research_agents.graph import build_graph


class FakeFinam:
    def __init__(self):
        self._assets_metadata = [
            {"symbol": "SBER@MISX", "ticker": "SBER", "mic": "MISX", "type": "stock"},
            {"symbol": "LKOH@MISX", "ticker": "LKOH", "mic": "MISX", "type": "stock"},
            {"symbol": "SiZ6@RTSX", "ticker": "SiZ6", "mic": "RTSX", "type": "future",
             "future_details": {"contract_size": 1000}},
            {"symbol": "SBER-C-30000@RTSX", "ticker": "SBER-C-30000", "mic": "RTSX",
             "type": "option"},
            {"symbol": "ETF@MISX", "ticker": "ETF", "mic": "MISX", "type": "etf"},
            {"symbol": "UNKNOWN@MISX", "ticker": "UNKNOWN", "mic": "MISX", "type": "other"},
            {"symbol": "OLD@MISX", "ticker": "OLD", "mic": "MISX", "type": "stock",
             "is_archived": True},
        ]

    def authenticate(self):
        return None

    def _load_assets(self):
        return None

    def resolve_symbol(self, symbol):
        normalized = symbol.upper()
        if normalized in {"SBER@MISX", "LKOH@MISX", "SIZ6@RTSX"}:
            return normalized
        raise LookupError(symbol)


@patch("research_agents.graph._load_moex_listing_levels", return_value=({"SBER": 1, "LKOH": 2}, {"status": "loaded", "source": "MOEX_ISS_LISTLEVEL"}))
@patch("research_agents.graph._load_moex_futures_activity", return_value=({"SIZ6@RTSX": {"turnover_rub": 1000, "trades": 100, "open_interest": 50}}, {"status": "loaded"}))
def test_graph_discovers_only_supported_active_stocks_and_top_futures(_futures_activity, _listing_metadata):
    result = build_graph(client_factory=FakeFinam).invoke({})
    assert result["status"] == "PASS"
    assert result["counts"] == {"stocks": 2, "futures": 1, "total": 3, "stocks_listing_level_1": 1, "stocks_listing_level_2": 1, "stocks_listing_level_3": 0, "stocks_listing_level_unknown": 0}
    assert result["metadata_diagnostics"]["mic_counts"]["MISX"] == 4
    assert result["metadata_diagnostics"]["type_counts_by_mic"]["MISX"]["stock"] == 2
    assert [item["symbol"] for item in result["instruments"]] == [
        "SBER@MISX", "LKOH@MISX", "SIZ6@RTSX"
    ]
    assert result["instruments"][0]["listing_level"] == 1
    assert result["instruments"][1]["listing_level"] == 2
    assert result["instruments"][2]["moex_activity"]["turnover_rub"] == 1000


def test_graph_fails_closed_when_moex_listing_metadata_is_unavailable():
    with patch("research_agents.graph._load_moex_listing_levels", return_value=({}, {"status": "unavailable"})), \
         patch("research_agents.graph._load_moex_futures_activity", return_value=({}, {"status": "unavailable"})):
        result = build_graph(client_factory=FakeFinam).invoke({})
    assert result["status"] == "EMPTY_UNIVERSE"
    assert result["counts"]["total"] == 0
    assert result["metadata_diagnostics"]["shares_excluded_by_listing_level"]["unknown"] == 2


def test_graph_reports_empty_universe():
    class EmptyFinam(FakeFinam):
        def __init__(self):
            self._assets_metadata = []

    with patch("research_agents.graph._load_moex_listing_levels", return_value=({}, {"status": "loaded"})), \
         patch("research_agents.graph._load_moex_futures_activity", return_value=({}, {"status": "loaded"})):
        result = build_graph(client_factory=EmptyFinam).invoke({})
    assert result["status"] == "EMPTY_UNIVERSE"
    assert result["counts"]["total"] == 0
