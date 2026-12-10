import unittest

from signal_hub.market_scanner import _candidate_universe


class FakeFinam:
    def __init__(self):
        self._assets_metadata = [
            {"ticker": "SiZ6", "mic": "RTSX", "type": "future", "future_details": {"x": 1}},
            {"ticker": "BRZ6", "mic": "RTSX", "type": "future", "future_details": {"x": 1}},
            {"ticker": "SBER", "mic": "MISX", "type": "stock"},
            {"ticker": "BAD", "mic": "RTSX", "type": "bond"},
        ]
        self.loaded = False

    def _load_assets(self):
        self.loaded = True

    def resolve_symbol(self, symbol):
        if symbol in {"SBER", "SIZ6@RTSX", "BRZ6@RTSX"}:
            return symbol if "@" in symbol else f"{symbol}@MISX"
        raise LookupError(symbol)


class MarketScannerTests(unittest.TestCase):
    def test_universe_uses_only_finams_verified_stocks_and_futures(self):
        client = FakeFinam()
        symbols = _candidate_universe(client)
        self.assertTrue(client.loaded)
        self.assertIn("SBER@MISX", symbols)
        self.assertIn("BRZ6@RTSX", symbols)
        self.assertIn("SIZ6@RTSX", symbols)
        self.assertNotIn("BAD@RTSX", symbols)

    def test_universe_deduplicates_symbols(self):
        client = FakeFinam()
        client._assets_metadata.append({
            "ticker": "SBER", "mic": "MISX", "type": "stock"
        })
        symbols = _candidate_universe(client)
        self.assertEqual(len(symbols), len(set(symbols)))


if __name__ == "__main__":
    unittest.main()
