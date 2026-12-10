import unittest

from signal_hub.market_scanner import (
    _apply_shadow_evidence_gates,
    _candidate_universe,
    _context_for_direction,
    _prime_worker_asset_directory,
)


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

    def test_shadow_gate_accepts_two_independent_agent_analyses_without_external_sources(self):
        candidate = {"independent_sources": 0,
                     "market_context": {"reliable": True, "aligned": True}}
        review = {"status": "approved", "reasons": [], "opinions": [
            {"agent": "source_verifier", "verdict": "approve", "confidence": 95},
            {"agent": "technical_analyst", "verdict": "approve", "confidence": 90},
            {"agent": "market_context_analyst", "verdict": "uncertain", "confidence": 30},
            {"agent": "ai_reviewer", "verdict": "approve", "confidence": 85},
            {"agent": "risk_critic", "verdict": "approve", "confidence": 80},
        ]}
        result = _apply_shadow_evidence_gates(review, candidate)
        self.assertEqual(result["status"], "approved")
        self.assertEqual(result["analyst_support_count"], 2)
        self.assertEqual(result["independent_sources"], 0)

    def test_shadow_gate_rejects_if_fewer_than_two_analysts_support(self):
        candidate = {"market_context": {}}
        review = {"status": "approved", "reasons": [], "opinions": [
            {"agent": "source_verifier", "verdict": "approve"},
            {"agent": "technical_analyst", "verdict": "approve", "confidence": 90},
            {"agent": "market_context_analyst", "verdict": "uncertain", "confidence": 30},
            {"agent": "ai_reviewer", "verdict": "uncertain", "confidence": 40},
            {"agent": "risk_critic", "verdict": "approve"},
        ]}
        self.assertEqual(_apply_shadow_evidence_gates(review, candidate)["status"], "rejected")

    def test_shadow_gate_requires_risk_and_source_approval(self):
        candidate = {"market_context": {}}
        opinions = [
            {"agent": "source_verifier", "verdict": "approve"},
            {"agent": "technical_analyst", "verdict": "approve", "confidence": 90},
            {"agent": "market_context_analyst", "verdict": "uncertain", "confidence": 30},
            {"agent": "ai_reviewer", "verdict": "approve", "confidence": 85},
            {"agent": "risk_critic", "verdict": "reject"},
        ]
        self.assertEqual(_apply_shadow_evidence_gates(
            {"status": "approved", "reasons": [], "opinions": opinions}, candidate
        )["status"], "rejected")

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
