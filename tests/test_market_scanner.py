import unittest

from signal_hub.market_scanner import (_apply_shadow_evidence_gates, _candidate_universe,\n                                        _context_for_direction, _prime_worker_asset_directory)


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
    def test_worker_reuses_catalogue_without_sharing_session(self):
        catalogue = FakeFinam()
        catalogue._assets_by_ticker = {"SBER@MISX": "SBER@MISX"}
        worker = FakeFinam()
        _prime_worker_asset_directory(worker, catalogue)
        self.assertEqual(worker._assets_by_ticker, catalogue._assets_by_ticker)
        self.assertIsNot(worker._assets_by_ticker, catalogue._assets_by_ticker)
        self.assertEqual(worker._assets_metadata, catalogue._assets_metadata)
        self.assertIsNot(worker._assets_metadata, catalogue._assets_metadata)
        self.assertFalse(worker.loaded)

    def test_shadow_gate_rejects_without_independent_sources_even_if_market_context_aligns(self):
        candidate = {"independent_sources": 0,
                     "market_context": {"reliable": True, "aligned": True}}
        review = {"status": "approved", "reasons": []}
        result = _apply_shadow_evidence_gates(review, candidate)
        self.assertEqual(result["status"], "rejected")
        self.assertTrue(any("двух независимых" in reason for reason in result["reasons"]))

    def test_shadow_gate_requires_both_independent_sources_and_market_context(self):
        candidate = {"independent_sources": 2,
                     "market_context": {"reliable": True, "aligned": True}}
        review = {"status": "approved", "reasons": []}
        result = _apply_shadow_evidence_gates(review, candidate)
        self.assertEqual(result["status"], "approved")

    def test_unavailable_or_opposing_market_context_fails_closed(self):
        review = {"status": "approved", "reasons": []}
        candidate = {"independent_sources": 2, "market_context": {"reliable": True, "aligned": False}}
        self.assertEqual(_apply_shadow_evidence_gates(review, candidate)["status"], "rejected")
        candidate["market_context"] = {}
        self.assertEqual(_apply_shadow_evidence_gates(review, candidate)["status"], "rejected")

    def test_imoex_context_alignment_is_directional_and_flat_is_neutral(self):
        context = {"reliable": True, "change_5_sessions_pct": 1.2}
        self.assertTrue(_context_for_direction(context, "LONG")["aligned"])
        self.assertFalse(_context_for_direction(context, "SHORT")["aligned"])
        flat = _context_for_direction({"reliable": True, "change_5_sessions_pct": 0.05}, "LONG")
        self.assertFalse(flat["aligned"])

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
