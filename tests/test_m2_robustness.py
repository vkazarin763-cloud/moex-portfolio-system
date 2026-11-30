import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from m2_robustness import WINDOWS, evaluate_windows, summarize


def bars(n=600):
    result = []
    for i in range(n):
        close = 100 + i * 0.1
        result.append({"date": f"2024-01-{(i % 28)+1:02d}", "open": close,
                       "high": close + 1, "low": close - 1, "close": close, "volume": 1000})
    return result


class M2RobustnessTests(unittest.TestCase):
    def test_windows_are_three_non_overlapping_oos_slices(self):
        self.assertEqual(len(WINDOWS), 3)
        self.assertEqual(WINDOWS[0][0], 0.70)
        self.assertEqual(WINDOWS[-1][1], 1.00)
        self.assertEqual(WINDOWS[0][1], WINDOWS[1][0])
        self.assertEqual(WINDOWS[1][1], WINDOWS[2][0])

    def test_flagged_instrument_is_excluded_from_summary(self):
        rows = [
            {"symbol": "AAA", "strategy": "donchian_20", "window": 1, "ranking_eligible": True, "total_return": 0.1, "max_drawdown": -0.1},
            {"symbol": "BBB", "strategy": "donchian_20", "window": 1, "ranking_eligible": False, "total_return": 9.0, "max_drawdown": -0.9},
        ]
        summary = summarize(rows)
        self.assertEqual(summary["strategies"]["donchian_20"]["instrument_window_count"], 1)
        self.assertEqual(summary["strategies"]["donchian_20"]["positive_windows"], 1)

    def test_evaluate_windows_emits_all_strategies_for_each_window(self):
        rows = evaluate_windows(bars(), "AAA", "no_flags")
        self.assertEqual(len(rows), 12)
        self.assertEqual({r["window"] for r in rows}, {1, 2, 3})
        self.assertTrue(all(r["ranking_eligible"] for r in rows))


if __name__ == "__main__":
    unittest.main()
