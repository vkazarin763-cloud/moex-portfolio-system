import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone

from signal_hub.finam_marketdata import FinamMarketData
from signal_hub.market_scanner import (
    _apply_shadow_evidence_gates,
    _assess_liquidity,
    _candidate_universe,
    _fetch_finam_imoex_context,
    _cloudflare_signal_payload,
    _context_for_direction,
    _positive_finite_quote_number,
    _http_status_from_exception,
    _pace_request_start,
    _prime_worker_asset_directory,
    _rotating_market_sample,
    _validate_future_candidates,
)


class FakeFinam:
    def __init__(self):
        self._assets_metadata = [
            {"ticker": "SiZ6", "mic": "RTSX", "type": "future", "future_details": {"x": 1}},
            {"ticker": "BRZ6", "mic": "RTSX", "type": "future", "future_details": {"x": 1}},
            {"ticker": "ETHUSDPERPA", "mic": "RUSX", "type": "future", "future_details": {"x": 1}},
            {"ticker": "BTCUSDF", "mic": "RTSX", "type": "future", "future_details": {"x": 1}},
            {"ticker": "SBER", "mic": "MISX", "type": "stock"},
            {"ticker": "BAD", "mic": "RTSX", "type": "bond"},
        ]
        self.loaded = False

    def _load_assets(self):
        self.loaded = True

    def resolve_symbol(self, symbol):
        if symbol in {"SBER", "SIZ6@RTSX", "BRZ6@RTSX", "BTCUSDF@RTSX", "ETHUSDPERPA@RUSX"}:
            return symbol if "@" in symbol else f"{symbol}@MISX"
        if symbol.endswith("@RTSX") or symbol.endswith("@RUSX"):
            return symbol
        raise LookupError(symbol)


class MarketScannerTests(unittest.TestCase):
    def test_quote_request_pacer_enforces_global_spacing_between_workers(self):
        lock = __import__("threading").Lock()
        next_request_at = [0.0]
        with patch("signal_hub.market_scanner.perf_counter", side_effect=[10.0, 10.0, 10.1, 10.34]):
            with patch("signal_hub.market_scanner.sleep") as mocked_sleep:
                _pace_request_start(lock, next_request_at, 0.34)
                _pace_request_start(lock, next_request_at, 0.34)
        mocked_sleep.assert_called_once()
        self.assertAlmostEqual(mocked_sleep.call_args.args[0], 0.24)
        self.assertAlmostEqual(next_request_at[0], 0.68 + 10.0)

    def test_quote_number_rejects_missing_malformed_nonfinite_and_nonpositive_values(self):
        for value in (None, "", "bad", float("nan"), float("inf"), 0, -1):
            self.assertIsNone(_positive_finite_quote_number(value))
        self.assertEqual(_positive_finite_quote_number("12.5"), 12.5)

    def test_quote_http_diagnostics_groups_404_by_mic_and_keeps_instrument_samples(self):
        from signal_hub.market_scanner import _quote_http_diagnostics
        result = _quote_http_diagnostics([
            {"instrument": "BRNX27@IFEU", "http_status": 404,
             "error_type": "HTTPError", "reason": "Not Found"},
            {"instrument": "MMEZ27@IFUS", "http_status": 404,
             "error_type": "HTTPError", "reason": "Not Found"},
            {"instrument": "SBER@MISX", "http_status": 429,
             "error_type": "HTTPError", "reason": "Too Many Requests"},
            {"instrument": "BAD", "http_status": None,
             "error_type": "ValueError", "reason": "missing quote"},
        ])
        self.assertEqual(result["quote_http_status_counts_by_mic"]["IFEU"]["404"], 1)
        self.assertEqual(result["quote_http_status_counts_by_mic"]["IFUS"]["404"], 1)
        self.assertEqual(result["quote_http_status_counts_by_mic"]["MISX"]["429"], 1)
        self.assertEqual(len(result["quote_http_error_samples"]), 3)
        self.assertEqual(result["quote_http_error_samples"][0]["instrument"], "BRNX27@IFEU")

    def test_http_error_status_is_preserved_as_429_not_generic_error(self):
        import urllib.error
        from signal_hub.market_scanner import _http_status_from_exception
        error = urllib.error.HTTPError("https://api.finam.ru/quote", 429, "Too Many Requests", {}, None)
        self.assertEqual(_http_status_from_exception(error), 429)

    def test_cloudflare_payload_contains_finam_plan_and_deterministic_id(self):
        candidate = {
            "instrument": "SBER@MISX",
            "direction": "LONG",
            "published_at": "2026-12-10T17:00:00+00:00",
            "horizon": "intraday",
            "trade_plan": {
                "available": True,
                "entry": 250.5,
                "stop": 245.0,
                "targets": [261.5, 266.0, 272.0],
            },
        }
        payload = _cloudflare_signal_payload(
            candidate, "https://github.com/example/repo/actions/runs/123"
        )
        self.assertEqual(payload["origin"], "ai_agents")
        self.assertEqual(payload["entry_price"], 250.5)
        self.assertEqual(payload["stop_price"], 245.0)
        self.assertEqual(payload["target_prices"], [261.5, 266.0, 272.0])
        self.assertEqual(len(payload["signal_id"]), 64)
        self.assertEqual(payload["source_url"],
                         "https://github.com/example/repo/actions/runs/123")

    def test_liquidity_assessment_uses_only_closed_h1_volume_and_spread(self):
        now = datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc)
        bars = []
        for index in range(20):
            stamp = now - timedelta(hours=20 - index)
            bars.append({
                "timestamp": stamp.isoformat(),
                "volume": {"value": "1000" if index < 12 else "0"},
                "is_data_snapshot": False,
            })
        result = _assess_liquidity({"bid": 99.9, "ask": 100.1}, bars, now)
        self.assertTrue(result["confirmed"])
        self.assertEqual(result["h1_bars_checked"], 20)
        self.assertEqual(result["active_h1_bars"], 12)
        self.assertAlmostEqual(result["spread_pct"], 0.2)

    def test_liquidity_assessment_rejects_wide_spread(self):
        now = datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc)
        bars = [
            {"timestamp": (now - timedelta(hours=20 - i)).isoformat(),
             "volume": {"value": "100"}, "is_data_snapshot": False}
            for i in range(20)
        ]
        result = _assess_liquidity({"bid": 99.7, "ask": 100.3}, bars, now)
        self.assertFalse(result["confirmed"])
        self.assertIn("Спред", result["reason"])

    def test_imoex_index_can_resolve_by_exact_catalogue_identity_on_non_default_mic(self):
        class IndexClient:
            _assets_metadata = [
                {"ticker": "IMOEX", "symbol": "IMOEX@RTSX", "mic": "RTSX",
                 "type": "INDICES", "is_archived": False}
            ]
            def resolve_symbol(self, symbol):
                if symbol == "IMOEX@RTSX":
                    return symbol
                raise LookupError(symbol)
        from signal_hub.market_scanner import _resolve_finam_index_symbol
        self.assertEqual(_resolve_finam_index_symbol(IndexClient(), "IMOEX"), "IMOEX@RTSX")

    def test_future_metadata_errors_are_reported_with_instrument(self):
        from signal_hub.market_scanner import _validate_future_candidates
        quotes = {"FUT1@RTSX": {"open_interest": 100}}
        accepted, diagnostics = _validate_future_candidates(
            FakeFinam(), ["FUT1@RTSX"], quotes,
            detail_fetcher=lambda symbol: (_ for _ in ()).throw(RuntimeError("429 Too Many Requests")),
        )
        self.assertEqual(accepted, [])
        self.assertEqual(diagnostics["metadata_errors"], 1)
        self.assertEqual(diagnostics["metadata_error_samples"][0]["instrument"], "FUT1@RTSX")
        self.assertIn("429", diagnostics["metadata_error_samples"][0]["error"])

    def test_ai_confidence_uses_provider_specific_agent_name(self):
        opinions = [
            {"agent": "ai_reviewer_groq", "confidence": 85},
            {"agent": "technical_analyst", "confidence": 90},
        ]
        confidence = next(
            (int(op.get("confidence") or 0) for op in opinions
             if str(op.get("agent") or "").startswith("ai_reviewer")), None
        )
        self.assertEqual(confidence, 85)

    def test_imoex_fetch_records_failure_reason(self):
        class MissingIndex:
            def resolve_symbol(self, symbol):
                raise LookupError("IMOEX not found")
        diagnostics = {}
        result = _fetch_finam_imoex_context(
            MissingIndex(), datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc),
            diagnostics,
        )
        self.assertIsNone(result)
        self.assertEqual(diagnostics["status"], "unavailable")
        self.assertIn("LookupError", diagnostics["reason"])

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
            {"agent": "liquidity_analyst", "verdict": "approve", "confidence": 85},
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

    def test_shadow_gate_requires_liquidity_approval_before_delivery(self):
        candidate = {"market_context": {}}
        opinions = [
            {"agent": "source_verifier", "verdict": "approve"},
            {"agent": "technical_analyst", "verdict": "approve", "confidence": 90},
            {"agent": "ai_reviewer", "verdict": "approve", "confidence": 85},
            {"agent": "risk_critic", "verdict": "approve"},
            {"agent": "liquidity_analyst", "verdict": "uncertain", "confidence": 25},
        ]
        result = _apply_shadow_evidence_gates(
            {"status": "approved", "reasons": [], "opinions": opinions}, candidate
        )
        self.assertEqual(result["status"], "rejected")
        self.assertTrue(any("ликвидности" in reason.lower() for reason in result["reasons"]))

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

    def test_universe_includes_all_finams_shares_and_futures_regardless_of_qualification(self):
        client = FakeFinam()
        symbols = _candidate_universe(client)
        self.assertTrue(client.loaded)
        self.assertIn("SBER@MISX", symbols)
        self.assertIn("BRZ6@RTSX", symbols)
        self.assertIn("SIZ6@RTSX", symbols)
        self.assertNotIn("BAD@RTSX", symbols)
        self.assertEqual(client._universe_diagnostics["futures_excluded_count"], 0)
        self.assertIn("ETHUSDPERPA@RUSX", symbols)
        self.assertIn("BTCUSDF@RTSX", symbols)
        self.assertEqual(client._universe_diagnostics["qualification_filter"], "disabled")
        schema = client._universe_diagnostics["catalogue_schema"]
        self.assertEqual(schema["type_values"]["future"], 4)
        self.assertEqual(schema["type_values"]["stock"], 1)
        self.assertTrue(schema["samples"])
        self.assertIn("ticker", schema["samples"][0])
        self.assertIn("mic", schema["samples"][0])
        self.assertEqual(set(client._universe_diagnostics["futures_symbols"]), {
            "SIZ6@RTSX", "BRZ6@RTSX", "ETHUSDPERPA@RUSX", "BTCUSDF@RTSX"
        })


    def test_universe_includes_all_futures_without_old_cap(self):
        client = FakeFinam()
        for index in range(20):
            client._assets_metadata.append({
                "ticker": f"TEST{index}Z6", "mic": "RTSX", "type": "future",
                "future_details": {"x": 1},
            })
        symbols = _candidate_universe(client)
        self.assertGreaterEqual(
            sum(symbol.endswith("@RTSX") for symbol in symbols), 22
        )
        self.assertEqual(client._universe_diagnostics["futures_excluded_count"], 0)

    def test_finam_catalogue_uses_only_active_paginated_endpoint(self):
        class Response:
            def __init__(self, payload):
                self.payload = payload
            def raise_for_status(self):
                return None
            def json(self):
                return self.payload

        class Session:
            def __init__(self):
                self.urls = []
            def get(self, url, headers, timeout):
                self.urls.append(url)
                if len(self.urls) == 1:
                    return Response({
                        "assets": [
                            {"ticker": "SBER", "symbol": "SBER@MISX", "mic": "MISX", "type": "stock"},
                            {"ticker": "OLD", "symbol": "OLD@RTSX", "mic": "RTSX", "type": "future", "is_archived": True},
                            {"ticker": "INACTIVE", "symbol": "INACTIVE@RTSX", "mic": "RTSX", "type": "future", "is_active": False},
                        ],
                        "next_cursor": "page-2",
                    })
                return Response({
                    "assets": [
                        {"ticker": "SiZ6", "symbol": "SiZ6@RTSX", "mic": "RTSX", "type": "future"}
                    ],
                    "next_cursor": None,
                })

        client = FinamMarketData.__new__(FinamMarketData)
        client.secret = "test"
        client.session = Session()
        client.token = "read-only-test-token"
        client._assets_by_ticker = None
        client._assets_metadata = None
        client._load_assets()

        self.assertEqual(len(client.session.urls), 2)
        self.assertTrue(all("/v1/assets/all?" in url and "only_active=true" in url
                            for url in client.session.urls))
        self.assertEqual(
            {item["ticker"] for item in client._assets_metadata},
            {"SBER", "SiZ6"},
        )
        self.assertEqual(client._assets_load_diagnostics["pages"], 2)
        self.assertEqual(client._assets_load_diagnostics["assets_returned"], 4)

    def test_future_classification_rejects_non_future_expired_and_malformed_assets(self):
        from datetime import date
        client = FakeFinam()
        client._assets_metadata = []
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        client._assets_metadata.extend([
            {"ticker": "BONDLIKE", "mic": "RTSX", "type": "bond",
             "future_details": {"expiration_date": "2027-01-01"}},
            {"ticker": "OLDZ6", "mic": "RTSX", "type": "TYPE_FUTURE",
             "future_details": {"expiration_date": yesterday}},
            {"ticker": "BROKEN", "mic": "RTSX", "type": "future",
             "future_details": {"expiration_date": "not-a-date"}},
            {"ticker": "NODATA", "mic": "RTSX", "type": "future"},
        ])
        symbols = _candidate_universe(client)
        self.assertNotIn("BONDLIKE@RTSX", symbols)
        self.assertNotIn("OLDZ6@RTSX", symbols)
        self.assertNotIn("BROKEN@RTSX", symbols)
        self.assertIn("NODATA@RTSX", symbols)  # Details are checked through GetAsset after quote ranking.
        counts = client._universe_diagnostics["future_classification"]
        self.assertEqual(counts["excluded_non_future_type"], 1)
        self.assertEqual(counts["excluded_expired_or_invalid_expiration"], 2)
        self.assertEqual(counts["metadata_pending"], 1)

    def test_future_classification_keeps_future_expiry_and_perpetual_without_date(self):
        from datetime import date
        client = FakeFinam()
        client._assets_metadata = []
        future_day = (date.today() + timedelta(days=30)).isoformat()
        client._assets_metadata.extend([
            {"ticker": "NEWZ7", "mic": "RTSX", "type": "TYPE_FUTURE",
             "future_details": {"expiration_date": future_day}},
            {"ticker": "PERP", "mic": "RUSX", "type": "future",
             "future_details": {"contract_size": {"value": "1"}}},
        ])
        symbols = _candidate_universe(client)
        self.assertIn("NEWZ7@RTSX", symbols)
        self.assertIn("PERP@RUSX", symbols)
        self.assertEqual(
            client._universe_diagnostics["future_classification"]["accepted_without_expiration_date"],
            1,
        )

    def test_rotating_quote_sample_is_bounded_stratified_and_changes_by_slot(self):
        now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
        symbols = (
            [f"SHARE{i}@MISX" for i in range(25)]
            + [f"FUT{i}@RTSX" for i in range(25)]
            + [f"FUT{i}@RUSX" for i in range(25)]
        )
        first = _rotating_market_sample(symbols, 12, now, "futures")
        repeated = _rotating_market_sample(symbols, 12, now, "futures")
        next_slot = _rotating_market_sample(
            symbols, 12, now + timedelta(seconds=900), "futures"
        )
        self.assertEqual(len(first), 12)
        self.assertEqual(first, repeated)
        self.assertEqual({item.rsplit("@", 1)[1] for item in first},
                         {"MISX", "RTSX", "RUSX"})
        self.assertNotEqual(first, next_slot)
        self.assertTrue(set(first).issubset(set(symbols)))


    def test_universe_deduplicates_symbols(self):
        client = FakeFinam()
        client._assets_metadata.append({
            "ticker": "SBER", "mic": "MISX", "type": "stock"
        })
        symbols = _candidate_universe(client)
        self.assertEqual(len(symbols), len(set(symbols)))


if __name__ == "__main__":
    unittest.main()
