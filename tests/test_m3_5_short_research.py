import unittest
from scripts.m3_5_short_research import build_targets, evaluate_targets, run_research
from test_m3_portfolio import make_histories


class M35ShortResearchTests(unittest.TestCase):
    def test_short_targets_are_negative_and_capped(self):
        target = build_targets([], ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"], "short_only")
        self.assertEqual(len(target), 10)
        self.assertTrue(all(w < 0 for w in target.values()))
        self.assertAlmostEqual(sum(abs(w) for w in target.values()), 1.0)
        self.assertTrue(all(abs(w) <= 0.10 for w in target.values()))

    def test_long_short_has_both_sides_and_half_gross_targets(self):
        target = build_targets(["A", "B", "C", "D", "E"], ["F", "G", "H", "I", "J"], "long_short")
        self.assertEqual(len(target), 10)
        self.assertAlmostEqual(sum(w for w in target.values() if w > 0), 0.5)
        self.assertAlmostEqual(sum(-w for w in target.values() if w < 0), 0.5)

    def test_short_borrow_cost_reduces_returns(self):
        rows = [("d1", "d2")]
        prices = {"AAA": {"d1": 100.0, "d2": 90.0}}
        target = [{"AAA": -0.1}]
        low, *_ = evaluate_targets(rows, prices, target, 0.05)
        high, *_ = evaluate_targets(rows, prices, target, 0.30)
        self.assertGreater(low["total_return"], high["total_return"])

    def test_three_variants_and_borrow_sensitivity_are_reported(self):
        report = run_research(make_histories())
        self.assertEqual(set(report["aggregate_oos"]), {"long_only", "short_only", "long_short"})
        self.assertEqual(len(report["windows"]), 3)
        self.assertIn("borrow_15pct", report["aggregate_oos"]["short_only"])


if __name__ == "__main__":
    unittest.main()
