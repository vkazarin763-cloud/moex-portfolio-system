import unittest
from scripts.price_volume_disagreement_e06 import detect_events

def rows_for(volume=200, high=110, low=90, close=108, prev=100):
    rows=[]
    for i in range(21):
        rows.append({"date":f"2026-01-{i+1:02d}","open":100,"high":110,"low":90,
            "close":100,"volume":100})
    rows[-1].update({"high":high,"low":low,"close":close,"volume":volume})
    rows[-2]["close"]=prev
    return rows

class E06Tests(unittest.TestCase):
    def test_high_volume_ordinary_range_acceptance(self):
        e=detect_events(rows_for())[20]
        self.assertEqual(e["variant"],"E06_acceptance")
        self.assertEqual(e["direction"],1)
    def test_high_volume_ordinary_range_absorption(self):
        e=detect_events(rows_for(close=108,prev=110))[20]
        self.assertEqual(e["variant"],"E06_absorption")
        self.assertEqual(e["direction"],1)
    def test_low_volume_rejected(self):
        self.assertEqual(detect_events(rows_for(volume=120)),{})
    def test_wide_range_rejected(self):
        self.assertEqual(detect_events(rows_for(high=130,low=70)),{})
    def test_middle_close_rejected(self):
        self.assertEqual(detect_events(rows_for(close=100)),{})

if __name__=="__main__":
    unittest.main()
