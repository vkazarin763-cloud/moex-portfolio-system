import unittest
from datetime import date, timedelta

from research.carver_moex.carver_robustness import (
    RULE_NAMES, RULE_WEIGHT_SCENARIOS, build_rule_weight_sensitivity,
    build_idm_segment_summary,
)


class CarverRobustnessTests(unittest.TestCase):
    """Guard the diagnostic-only robustness report contract."""
    def _reports(self):
        reports = []
        start = date(2023, 1, 2)
        for secid, shift in (("A", 0.0), ("B", 1.0)):
            history = []
            for i in range(260):
                values = {}
                for j, name in enumerate(RULE_NAMES):
                    values[name] = max(-20.0, min(20.0, (i % 31 - 15) * (0.2 + j * 0.08) + shift))
                history.append({"date": (start + timedelta(days=7*i)).isoformat(), "rule_forecasts": values})
            reports.append({"secid": secid, "history": history})
        return reports

    def test_scenarios_are_explicit_and_normalized(self):
        self.assertEqual(set(RULE_WEIGHT_SCENARIOS), {"equal", "fast_tilt", "slow_tilt", "short_half_long_half"})
        for weights in RULE_WEIGHT_SCENARIOS.values():
            self.assertAlmostEqual(sum(weights.values()), 1.0)

    def test_rule_sensitivity_produces_diagnostics_only(self):
        result = build_rule_weight_sensitivity(self._reports())
        self.assertFalse(result["positions_generated"])
        self.assertEqual(set(result["instruments"]), {"A", "B"})
        self.assertIn("correlation_vs_equal", result["instruments"]["A"]["fast_tilt"])

    def test_idm_segment_summary(self):
        report = {
            "candidate_weights": {"x": {"A": 0.5, "B": 0.5}},
            "history": [
                {"date": "2025-01-02", "correlation_snapshot_date": "2024-12-31", "smoothed_idm": {"x": 1.2}},
                {"date": "2025-02-02", "correlation_snapshot_date": "2024-12-31", "smoothed_idm": {"x": 1.4}},
            ],
            "latest": {"date": "2025-02-02"},
        }
        result = build_idm_segment_summary(report)
        self.assertEqual(result["segments_by_calendar_year"]["2025"]["x"]["mean"], 1.3)
        self.assertFalse(result["positions_generated"])


if __name__ == "__main__":
    unittest.main()
