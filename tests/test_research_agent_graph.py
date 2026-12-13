import importlib.util
import unittest

if importlib.util.find_spec("langgraph") is None:
    raise unittest.SkipTest("LangGraph is installed only in the isolated scanner environment")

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


def test_graph_discovers_only_supported_active_stocks_and_futures():
    result = build_graph(client_factory=FakeFinam).invoke({})
    assert result["status"] == "PASS"
    assert result["counts"] == {"stocks": 2, "futures": 1, "total": 3}
    assert result["metadata_diagnostics"]["mic_counts"]["MISX"] == 4
    assert result["metadata_diagnostics"]["type_counts_by_mic"]["MISX"]["stock"] == 2
    assert {item["symbol"] for item in result["instruments"]} == {
        "SBER@MISX", "LKOH@MISX", "SIZ6@RTSX"
    }


def test_graph_reports_empty_universe():
    class EmptyFinam(FakeFinam):
        def __init__(self):
            self._assets_metadata = []

    result = build_graph(client_factory=EmptyFinam).invoke({})
    assert result["status"] == "EMPTY_UNIVERSE"
    assert result["counts"]["total"] == 0
