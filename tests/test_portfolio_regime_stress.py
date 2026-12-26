"""Synthetic only; exercises the pinned actual v2 classifier and adapter."""
import copy
import unittest
from datetime import timedelta
from market_regime.test_multigroup import NOW, sample
from market_regime.multigroup import classify_all
from portfolio_engine.fundamentals.regime_stress import stress


EXPOSURES = [
    {"id": "synthetic_a", "group": "equities", "sensitivity_pct_nav": 40},
    {"id": "synthetic_b", "group": "metals", "sensitivity_pct_nav": 10},
    {"id": "synthetic_c", "group": "energy", "sensitivity_pct_nav": -15},
    {"id": "synthetic_d", "group": "fx", "sensitivity_pct_nav": 5},
]


class Stress(unittest.TestCase):
    def setUp(self):
        self.report = classify_all(sample(), NOW)

    def test_classifier_contract(self):
        r = stress(self.report, EXPOSURES, NOW)
        self.assertEqual(r["combined_status"], "DIVERGENT")
        self.assertEqual(r["groups"]["equities"]["alignment"], "ALIGNED")
        self.assertEqual(r["groups"]["energy"]["alignment"], "ALIGNED")
        self.assertEqual(r["groups"]["fx"]["alignment"], "OPPOSED")
        self.assertFalse(r["weight_changes"])
        self.assertFalse(r["trading_enabled"])

    def test_scenarios(self):
        r = stress(self.report, EXPOSURES, NOW)
        self.assertEqual(r["static_scenario_pnl_pct_nav"],
                         {"broad_up": 2, "broad_down": -2, "range_up": .4, "range_down": -.4})
        self.assertEqual(r["independent_adverse_5pct_pnl_pct_nav"], -3.5)

    def test_stale(self):
        r = stress(self.report, EXPOSURES, NOW + timedelta(hours=1))
        self.assertEqual(r["combined_status"], "INSUFFICIENT")
        self.assertTrue(all(not g["usable"] for g in r["groups"].values()))

    def test_future(self):
        r = stress(self.report, EXPOSURES, NOW - timedelta(seconds=1))
        self.assertEqual(r["combined_status"], "INSUFFICIENT")

    def test_missing_group_coverage(self):
        self.report["groups"]["energy"]["coverage"] = 2
        r = stress(self.report, EXPOSURES, NOW)
        self.assertEqual(r["combined_status"], "INSUFFICIENT")
        self.assertFalse(r["groups"]["energy"]["usable"])
        self.assertTrue(r["groups"]["equities"]["usable"])

    def test_conflicting_metrics(self):
        self.report["groups"]["equities"]["market_move_pct"] = -2
        r = stress(self.report, EXPOSURES, NOW)
        self.assertEqual(r["groups"]["equities"]["reason"], "label_conflicts_with_metrics")

    def test_non_directional_range(self):
        self.report["groups"]["equities"].update(regime="RANGE", market_move_pct=0, advance_share=.5)
        r = stress(self.report, EXPOSURES[:1], NOW)
        self.assertEqual(r["combined_status"], "MIXED_OR_NON_DIRECTIONAL")
        self.assertEqual(r["groups"]["equities"]["alignment"], "NON_DIRECTIONAL")

    def test_missing_baseline(self):
        self.report["groups"]["equities"]["baseline_days"] = 7
        r = stress(self.report, EXPOSURES, NOW)
        self.assertFalse(r["groups"]["equities"]["usable"])

    def test_invalid_safety_flags(self):
        for flag, value in (("paper_only",False), ("trading_enabled",True), ("automatic_switching",True)):
            report = dict(self.report, **{flag:value})
            with self.assertRaises(ValueError):
                stress(report, EXPOSURES, NOW)

    def test_missing_required_group(self):
        del self.report["groups"]["fx"]
        with self.assertRaises(ValueError):
            stress(self.report, EXPOSURES, NOW)

    def test_invalid_exposures(self):
        for weight in (float("nan"), float("inf"), True, 1001, "10"):
            item = dict(EXPOSURES[0], sensitivity_pct_nav=weight)
            with self.assertRaises(ValueError):
                stress(self.report, [item], NOW)
        with self.assertRaises(ValueError):
            stress(self.report, [dict(EXPOSURES[0], group="unknown")], NOW)
        with self.assertRaises(ValueError):
            stress(self.report, EXPOSURES + EXPOSURES, NOW)

    def test_read_only(self):
        before, previous = copy.deepcopy(self.report), copy.deepcopy(EXPOSURES)
        stress(self.report, EXPOSURES, NOW)
        self.assertEqual(before, self.report)
        self.assertEqual(previous, EXPOSURES)


if __name__ == "__main__":
    unittest.main()
