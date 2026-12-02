import copy
import unittest

from scripts.validate_hypothesis_proposal import validate_proposal


def valid_proposal():
    return {
        "artifact_type": "strategy_hypothesis_proposal",
        "artifact_version": "1.0",
        "created_at_utc": "2026-12-02T10:00:00+00:00",
        "source": {
            "repository": "vkazarin763-cloud/moex-tradingagents",
            "data_source": "public MOEX ISS",
            "instrument": "SBER",
            "timeframe": "1d",
        },
        "sample": {
            "agent": "DataAnalyst", "observations": 2,
            "first_date": "2026-01-01", "last_date": "2026-01-02",
            "first_close": 100.0, "last_close": 101.0,
            "period_change_pct": 1.0, "min_close": 100.0, "max_close": 101.0,
            "scope": "descriptive statistics only; not a trading signal",
        },
        "hypotheses": [{
            "id": "trend_sma_20_50",
            "hypothesis": "Trend may persist.",
            "test_rule": "LONG above; SHORT below.",
            "minimum_history": 250,
            "status": "not_testable_on_current_sample",
        }],
        "independent_data_audit": {
            "agent": "Skeptic", "rows_checked": 2,
            "independent_period_change_pct": 1.0,
            "research_hypotheses_checked": 1, "checks_passed": True, "issues": [],
        },
        "validation_plan": ["Use chronological out-of-sample validation."],
        "performance_evaluation": None,
        "decision": "INSUFFICIENT_EVIDENCE",
        "limitations": ["This sample is not a backtest."],
    }


class HypothesisProposalValidatorTests(unittest.TestCase):
    def test_valid_proposal_passes(self):
        self.assertEqual(validate_proposal(valid_proposal()), [])

    def test_cannot_claim_evaluated_or_profitable(self):
        proposal = valid_proposal()
        proposal["decision"] = "CONFIRMATION_PASSED"
        self.assertTrue(validate_proposal(proposal))

    def test_performance_metrics_must_remain_null(self):
        proposal = valid_proposal()
        proposal["performance_evaluation"] = {"return_pct": 12.0}
        self.assertTrue(validate_proposal(proposal))

    def test_failed_skeptic_audit_is_rejected(self):
        proposal = valid_proposal()
        proposal["independent_data_audit"]["checks_passed"] = False
        self.assertTrue(validate_proposal(proposal))

    def test_untrusted_data_source_is_rejected(self):
        proposal = valid_proposal()
        proposal["source"]["data_source"] = "invented"
        self.assertTrue(validate_proposal(proposal))

    def test_input_is_not_mutated(self):
        proposal = valid_proposal()
        before = copy.deepcopy(proposal)
        validate_proposal(proposal)
        self.assertEqual(proposal, before)


if __name__ == "__main__":
    unittest.main()
