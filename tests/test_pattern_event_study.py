import unittest
from scripts.pattern_event_study import event_at, split_for, summarize

def make_rows(n=40):
    rows=[]
    for i in range(n):
        close=100.0+i*0.1
        rows.append({"date":f"2024-01-{i+1:02d}","open":close-0.05,
                     "high":close+0.1,"low":close-0.1,"close":close,
                     "volume":1000})
    return rows

class PatternEventStudyTests(unittest.TestCase):
    def test_event_detection_uses_only_current_and_past_rows(self):
        rows=make_rows()
        before=event_at(rows,25)
        changed=[dict(x) for x in rows]
        for row in changed[26:]:
            row["close"]*=5; row["high"]*=5; row["low"]*=5; row["volume"]*=10
        self.assertEqual(before,event_at(changed,25))

    def test_split_purges_cross_boundary_targets(self):
        self.assertIsNone(split_for("2024-12-30","2025-01-03"))
        self.assertEqual(split_for("2024-12-20","2024-12-27"),"train")
        self.assertIsNone(split_for("2025-12-30","2026-01-05"))
        self.assertEqual(split_for("2025-03-01","2025-03-05"),"validation")
        self.assertEqual(split_for("2026-01-05","2026-01-12"),"untouched_test")

    def test_costs_and_statistics(self):
        stats=summarize([0.02,-0.01,0.01])
        self.assertEqual(stats["trades"],3)
        self.assertAlmostEqual(stats["win_rate_pct"],200/3)
        self.assertAlmostEqual(stats["profit_factor"],3.0)

    def test_event_ids_are_not_optimized_from_results(self):
        self.assertEqual(event_at(make_rows(),5),[])

if __name__=="__main__":
    unittest.main()
