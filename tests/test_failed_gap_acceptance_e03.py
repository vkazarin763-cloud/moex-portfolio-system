import unittest
from scripts.failed_gap_acceptance_e03 import quantile, classify, build_trades

class E03Tests(unittest.TestCase):
    def test_quantile_interpolation(self):
        self.assertAlmostEqual(quantile([0,1,2,3],.5),1.5)

    def test_up_gap_rejection_and_control(self):
        threshold=.02
        rejected={"abs_gap":.03,"gap":.03,"retrace_fraction":.6,
                  "crossed_previous_close":False}
        control={"abs_gap":.03,"gap":.03,"retrace_fraction":.2,
                 "crossed_previous_close":False}
        self.assertEqual(classify(rejected,threshold),"failed_gap_50pct")
        self.assertEqual(classify(control,threshold),"ordinary_gap_control")

    def test_gap_down_strict_cross(self):
        rejected={"abs_gap":.04,"gap":-.04,"retrace_fraction":1.1,
                  "crossed_previous_close":True}
        self.assertEqual(classify(rejected,.02),"failed_gap_50pct")
        rows=[
          {"date":"2024-01-01","open":100,"close":100},
          {"date":"2024-01-02","open":96,"close":99},
          {"date":"2024-01-03","open":99,"close":100},
          {"date":"2024-01-04","open":100,"close":102},
          {"date":"2024-01-05","open":102,"close":103},
          {"date":"2024-01-08","open":103,"close":104},
        ]
        prepared={"X":[None,
          {"date":"2024-01-02","open":96,"close":99,"prev_close":100,
           "gap":-.04,"abs_gap":.04,"gap_direction":"down",
           "retrace_fraction":.75,"crossed_previous_close":False},
          {"date":"2024-01-03","open":99,"close":100},\n          {"date":"2024-01-04","open":100,"close":101},\n          {"date":"2024-01-05","open":101,"close":102},\n          {"date":"2024-01-08","open":102,"close":103}]}
        # A trade can only be emitted when the next-session entry and H-session exit exist.
        result=build_trades(prepared,.02,1,"retrace_50pct")
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["direction"],"LONG")
        self.assertEqual(result[0]["entry_date"],"2024-01-03")

    def test_up_gap_fades_short(self):
        prepared={"X":[None,
          {"date":"2024-01-02","open":104,"close":102,"prev_close":100,
           "gap":.04,"abs_gap":.04,"gap_direction":"up",
           "retrace_fraction":.5,"crossed_previous_close":False},
          {"date":"2024-01-03","open":102,"close":101},
          {"date":"2024-01-04","open":101,"close":100}]}
        result=build_trades(prepared,.02,1,"retrace_50pct")
        self.assertEqual(result[0]["direction"],"SHORT")
        self.assertEqual(result[0]["entry_date"],"2024-01-03")

if __name__ == "__main__":
    unittest.main()
