import unittest
from scripts.price_structure_hypotheses import structure_events

def bar(day,open_,high,low,close):
    return {"date":f"2024-01-{day:02d}","open":open_,"high":high,"low":low,"close":close,"volume":1000}

class PriceStructureHypothesisTests(unittest.TestCase):
    def test_lower_highs_failed_reclaim_is_short_event(self):
        rows=[bar(i,100,102,98,100) for i in range(1,23)]
        rows[17]=bar(18,99,101,97,99)
        rows[18]=bar(19,98,100,96,98)
        rows[19]=bar(20,97,99,95,96)
        rows[20]=bar(21,96,98,94,95)
        event=structure_events(rows)[20]
        self.assertTrue(event["A01_SHORT_failed_reclaim"])
        self.assertFalse(event["A01_LONG_failed_breakdown"])

    def test_inside_day_and_close_location_direction(self):
        rows=[bar(i,100,102,98,100) for i in range(1,23)]
        rows[20]=bar(21,100,101,99,100.8)
        event=structure_events(rows)[20]
        self.assertTrue(event["A02_inside_day"])
        self.assertEqual(event["A02_direction"],1)
        rows[20]=bar(21,100,101,99,99.2)
        event=structure_events(rows)[20]
        self.assertEqual(event["A02_direction"],-1)

    def test_no_future_rows_needed_for_event(self):
        rows=[bar(i,100,102,98,100) for i in range(1,23)]
        a=structure_events(rows)[20]
        rows[21]=bar(22,100,120,80,110)
        b=structure_events(rows)[20]
        self.assertEqual(a,b)

if __name__=="__main__": unittest.main()
