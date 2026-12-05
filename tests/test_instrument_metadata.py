import json
import tempfile
import unittest
from pathlib import Path

from signal_hub.instrument_metadata import describe_instrument, validate_trade_levels
from signal_hub.ledger import Ledger


class FakeFinam:
    def __init__(self, symbol, assets):
        self.symbol = symbol
        self._assets_metadata = assets

    def resolve_symbol(self, instrument):
        return self.symbol


class InstrumentMetadataTests(unittest.TestCase):
    def test_finам_catalog_identifies_future_and_underlying(self):
        client = FakeFinam("MXZ6@RTSX", [{
            "symbol": "MXZ6@RTSX", "ticker": "MXZ6", "mic": "RTSX",
            "type": "future", "future_details": {"underlying_symbol": "IMOEX"},
        }])
        result = describe_instrument(client, "MXZ6@RTSX")
        self.assertEqual(result["instrument_type"], "ФЬЮЧЕРС")
        self.assertEqual(result["instrument_type_source"], "каталог Finam")
        self.assertEqual(result["underlying_asset"], "IMOEX")

    def test_stock_mic_fallback_is_explicit(self):
        result = describe_instrument(None, "SBER@MISX")
        self.assertEqual(result["instrument_type"], "АКЦИЯ")
        self.assertIn("резервная", result["instrument_type_source"])

    def test_unknown_mic_is_not_guessed(self):
        result = describe_instrument(None, "ABC@XXXX")
        self.assertEqual(result["instrument_type"], "НЕ ОПРЕДЕЛЁН")

    def test_stop_and_targets_validate_for_short(self):
        result = validate_trade_levels("SHORT", 100.0, 105.0, [95.0, 90.0])
        self.assertEqual(result["stop_status"], "корректен относительно входа")
        self.assertEqual(result["target_status"], "2 корректных")
        self.assertEqual(result["level_warnings"], [])

    def test_wrong_side_stop_is_reported_not_rewritten(self):
        result = validate_trade_levels("SHORT", 100.0, 95.0, [105.0])
        self.assertIn("некорректно", result["level_warnings"][0])
        self.assertIn("ПРОВЕРИТЬ", result["stop_status"])

    def test_virtual_trade_report_contains_type_and_level_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Ledger(str(Path(tmp) / "signals.sqlite3"))
            signal = {
                "signal_id": "paper-1", "source": "test", "source_url": "https://example.test",
                "published_at": "2026-12-05T10:00:00+00:00",
                "collected_at": "2026-12-05T10:00:00+00:00",
                "instrument": "SBER@MISX", "direction": "SHORT", "horizon": "short",
                "timeframe": "H1", "entry_text": "market", "entry_price": None,
                "stop_price": 105.0, "target_prices": [95.0], "raw_text": "test",
                "completeness": "complete", "parse_notes": [],
            }
            ledger.save_signal(signal)
            self.assertTrue(ledger.open_virtual_trade(
                "paper-1", "2026-12-05T10:01:00+00:00", 100.0, "test quote"
            ))
            report = ledger.report()
            trade = report["virtual_trade_details"][0]
            self.assertEqual(trade["instrument_type"], "АКЦИЯ")
            self.assertEqual(trade["stop_status"], "корректен относительно входа")
            self.assertEqual(trade["target_status"], "1 корректных")
            self.assertEqual(report["performance_by_instrument_type"][0]["instrument_type"], "АКЦИЯ")
            ledger.close()


if __name__ == "__main__":
    unittest.main()
