import unittest
from research.carver_moex.carver_idm_sensitivity import build_idm_sensitivity

class CarverIdmSensitivityTests(unittest.TestCase):
    def setUp(self):
        self.matrix = {
            "IMOEXF": {"IMOEXF": 1.0, "CNYRUBF": 0.1, "USDRUBF": 0.1},
            "CNYRUBF": {"IMOEXF": 0.1, "CNYRUBF": 1.0, "USDRUBF": 0.8},
            "USDRUBF": {"IMOEXF": 0.1, "CNYRUBF": 0.8, "USDRUBF": 1.0},
        }
        self.weights = {
            "50_25_25": {"IMOEXF": .5, "CNYRUBF": .25, "USDRUBF": .25},
            "equal": {"IMOEXF": 1/3, "CNYRUBF": 1/3, "USDRUBF": 1/3},
        }

    def test_daily_idm_and_smoothing_are_causal(self):
        dates = [f"2025-01-{i:02d}" for i in range(1, 11)]
        full = build_idm_sensitivity(dates, [{"date": dates[0], "correlations": self.matrix}], self.weights)
        prefix = build_idm_sensitivity(dates[:6], [{"date": dates[0], "correlations": self.matrix}], self.weights)
        self.assertEqual(full["history"][:6], prefix["history"])
        self.assertEqual(full["history"][0]["raw_idm"], full["history"][0]["smoothed_idm"])
        self.assertFalse(full["positions_generated"])
        self.assertFalse(full["weights_approved"])

    def test_new_snapshot_only_applies_from_its_date(self):
        dates = ["2025-01-01", "2025-01-02", "2025-01-03"]
        changed = {k: dict(v) for k, v in self.matrix.items()}
        changed["CNYRUBF"]["USDRUBF"] = changed["USDRUBF"]["CNYRUBF"] = .2
        result = build_idm_sensitivity(dates, [
            {"date": dates[0], "correlations": self.matrix},
            {"date": dates[2], "correlations": changed},
        ], {"candidate": self.weights["50_25_25"]})
        self.assertEqual(result["history"][0]["correlation_snapshot_date"], dates[0])
        self.assertEqual(result["history"][1]["correlation_snapshot_date"], dates[0])
        self.assertEqual(result["history"][2]["correlation_snapshot_date"], dates[2])

    def test_no_data_fallback_is_neutral(self):
        fallback = {k: dict(v) for k, v in self.matrix.items()}
        for left in fallback:
            for right in fallback:
                fallback[left][right] = 1.0 if left == right else .99
        result = build_idm_sensitivity(["2023-12-15"], [
            {"date": "2023-12-15", "correlations": fallback, "no_data_fallback": True}
        ], {"candidate": self.weights["50_25_25"]})
        self.assertEqual(result["history"][0]["raw_idm"]["candidate"], 1.0)
        self.assertEqual(result["history"][0]["smoothed_idm"]["candidate"], 1.0)

    def test_invalid_weights_fail_closed(self):
        with self.assertRaises(ValueError):
            build_idm_sensitivity(["2025-01-01"], [{"date": "2025-01-01", "correlations": self.matrix}],
                {"bad": {"IMOEXF": .5, "CNYRUBF": .5, "USDRUBF": .5}})

    def test_no_future_snapshot_is_used(self):
        result = build_idm_sensitivity(["2025-01-01"], [{"date": "2025-01-02", "correlations": self.matrix}],
            {"candidate": self.weights["50_25_25"]})
        self.assertEqual(result["history"], [])
        self.assertIsNone(result["latest"])

if __name__ == "__main__":
    unittest.main()
