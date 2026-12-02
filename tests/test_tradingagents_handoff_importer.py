import unittest

from scripts.import_tradingagents_handoff import convert_handoff


class HandoffImportTests(unittest.TestCase):
    def fixtures(self):
        symbols = ["SBER", "GAZP"]
        handoff = {
            "report_type": "moex_strategy_research_handoff",
            "status": "HISTORICAL_BACKTEST_COMPLETED",
            "successful_tickers": symbols,
            "data_quality": {s: {"duplicates": 0, "invalid_ohlc": 0} for s in symbols},
            "methodology": {"execution_delay_bars": 1, "note": "Signal on close, execute one bar later."},
            "cost_assumptions": {"commission_bps_per_side": 5, "slippage_bps_per_side": 5},
            "limitations": ["Historical only."],
            "candidate_results": {"donchian_20": {"instruments": [
                {"ticker": s, "oos_return_pct": -1.0, "buy_hold_return_pct": 2.0,
                 "walk_forward_windows": [
                     {"start": "2025-01-01", "end": "2025-03-01", "observations": 40,
                      "metrics": {"total_return_pct": -1.0, "max_drawdown_pct": -5.0, "sharpe_rf0": -0.2}},
                     {"start": "2025-03-02", "end": "2025-03-04", "observations": 3,
                      "metrics": {"total_return_pct": 0.1, "max_drawdown_pct": -0.1, "sharpe_rf0": 0.1}},
                 ]} for s in symbols
            ]}},
        }
        source = {
            "researcher_proposals": {"candidates": [
                {"id": "donchian_20", "family": "donchian_breakout", "period": 20,
                 "rule": "LONG above prior high; SHORT below prior low."}
            ]},
            "instruments": {s: {"strategies": {"donchian_20": {
                "data_start": "2023-01-03", "data_end": "2026-03-04",
                "audit": {"status": "PASS"},
            }}} for s in symbols},
        }
        return handoff, source

    def test_converts_each_candidate_and_preserves_partial_window(self):
        handoff, source = self.fixtures()
        reports = convert_handoff(
            handoff, source, commit_sha="a" * 40,
            run_url="https://github.com/example/repo/actions/runs/1",
            created_at_utc="2026-12-02T07:43:35Z",
        )
        self.assertEqual(len(reports), 1)
        report = reports[0]
        self.assertEqual(report["candidate"]["strategy_id"], "donchian_20")
        self.assertEqual(len(report["evaluation"]["windows"]), 4)
        self.assertEqual(report["evaluation"]["windows"][-1]["observations"], 3)
        self.assertIsNone(report["market_data"]["quality"]["missing_observations"])
        self.assertEqual(report["decision"]["status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(report["audit"]["status"], "PASSED_WITH_WARNINGS")

    def test_rejects_candidate_coverage_mismatch(self):
        handoff, source = self.fixtures()
        handoff["candidate_results"]["extra"] = handoff["candidate_results"]["donchian_20"]
        with self.assertRaises(ValueError):
            convert_handoff(
                handoff, source, commit_sha="a" * 40,
                run_url="https://github.com/example/repo/actions/runs/1",
                created_at_utc="2026-12-02T07:43:35Z",
            )


if __name__ == "__main__":
    unittest.main()
