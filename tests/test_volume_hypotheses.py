import unittest
from scripts.volume_hypotheses import volume_events, collect_trades

def make_rows(n=25):
    rows=[]
    for i in range(n):
        rows.append({"date":f"2024-01-{i+1:02d}","open":100.0,"high":101.0,
                     "low":99.0,"close":100.0,"volume":1000.0})
    return rows

class VolumeHypothesisTests(unittest.TestCase):
    def test_absorption_requires_surge_and_narrow_range(self):
        rows=make_rows()
        rows[20].update({"high":100.5,"low":99.5,"close":100.4,"volume":3000})
        event=volume_events(rows)[20]
        self.assertTrue(event["B03_volume_surge_absorption"])
        self.assertFalse(event["B04_volume_surge_initiative"])

    def test_initiative_requires_surge_and_wide_range(self):
        rows=make_rows()
        rows[20].update({"high":103.0,"low":99.0,"close":102.8,"volume":3000})
        event=volume_events(rows)[20]
        self.assertTrue(event["B04_volume_surge_initiative"])
        self.assertFalse(event["B03_volume_surge_absorption"])

    def test_no_future_rows_needed_for_event(self):
        rows=make_rows()
        a=volume_events(rows)[20]
        rows[21].update({"high":150,"low":50,"close":120,"volume":999999})
        b=volume_events(rows)[20]
        self.assertEqual(a,b)

    def test_zero_volume_is_excluded(self):
        rows=make_rows()
        rows[20]["volume"]=0
        self.assertNotIn(20,volume_events(rows))

if __name__=="__main__": unittest.main()
