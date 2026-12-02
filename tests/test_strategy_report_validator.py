import copy
import unittest

from scripts.validate_strategy_report import paper_registry_eligibility, validate_report


def valid_report():
    return {
        "schema_version": "1.0",
        "report_id": "fixture-001",
        "created_at_utc": "2026-12-02T10:00:00Z",
        "source": {
            "repository": "vkazarin763-cloud/moex-tradingagents",
            "commit_sha": "a" * 40,
            "run_url": "https://github.com/vkazarin763-cloud/moex-tradingagents/actions/runs/123",
        },
        "market_data": {
            "exchange": "MOEX",
            "timeframe": "1d",
            "start_date": "2025-01-01",
            "end_date": "2026-01-01",
            "symbols": ["SBER", "LKOH"],
            "quality": {
                "duplicates": 0,
                "invalid_ohlc": 0,
                "missing_observations": 0,
                "notes": [],
            },
        },
        "candidate": {
            "strategy_id": "example-trend",
            "family": "trend",
            "rule": "Close above prior 20-bar high",
            "parameters": {"lookback": 20},
            "direction": "LONG_SHORT",
            "signal_timing": "signal at close t, execute at next bar open",
        },
        "evaluation": {
            "execution": {
                "delay_bars": 1,
                "commission_bps_per_side": 5,
                "slippage_bps_per_side": 5,
                "borrow_cost_assumption_annual_pct": 10,
            },
            "windows": [
                {"name": f"oos-{i}", "start_date": f"2025-0{i}-01", "end_date": f"2025-0{i}-28",
                 "observations": 20, "return_pct": 1.0, "max_drawdown_pct": -5.0, "sharpe": 0.2}
                for i in range(1, 4)
            ],
            "benchmarks": [{"name": "buy_and_hold", "return_pct": 0.5}],
        },
        "audit": {"status": "PASSED", "checks": ["no lookahead"], "limitations": []},
        "decision": {"status": "CONFIRMATION_PASSED", "reason": "Fixture only"},
    }


class StrategyReportValidatorTests(unittest.TestCase):
    def test_valid_report_passes_schema(self):
        self.assertEqual(validate_report(valid_report()), [])

    def test_missing_provenance_is_rejected(self):
        report = valid_report()
        del report["source"]["commit_sha"]
        self.assertTrue(validate_report(report))

    def test_invalid_date_format_is_rejected(self):
        report = valid_report()
        report["market_data"]["start_date"] = "not-a-date"
        self.assertTrue(validate_report(report))

    def test_duplicate_symbols_are_rejected(self):
        report = valid_report()
        report["market_data"]["symbols"] = ["SBER", "SBER"]
        self.assertTrue(validate_report(report))

    def test_candidate_never_enters_paper_registry(self):
        report = valid_report()
        report["decision"]["status"] = "CANDIDATE"
        eligible, reason = paper_registry_eligibility(report)
        self.assertFalse(eligible)
        self.assertEqual(reason, "confirmation_not_passed")

    def test_failed_audit_is_blocked(self):
        report = valid_report()
        report["audit"]["status"] = "PASSED_WITH_WARNINGS"
        eligible, reason = paper_registry_eligibility(report)
        self.assertFalse(eligible)
        self.assertEqual(reason, "independent_audit_not_passed")

    def test_even_confirmed_report_requires_local_revalidation(self):
        eligible, reason = paper_registry_eligibility(valid_report())
        self.assertFalse(eligible)
        self.assertEqual(reason, "requires_portfolio_system_independent_revalidation")

    def test_input_is_not_mutated(self):
        report = valid_report()
        before = copy.deepcopy(report)
        validate_report(report)
        self.assertEqual(report, before)


if __name__ == "__main__":
    unittest.main()
