import unittest
from scripts.dispersion_shock_compression_e07 import detect_events

def panel(values):
    dates=[f"2025-01-{i+1:02d}" for i in range(len(values))]
    return dates,{d:{"dispersion_iqr":v,"n":20,"market_median_return":0.001} for d,v in zip(dates,values)}

class E07Tests(unittest.TestCase):
    def test_shock_then_strong_compression_detected(self):
        dates,daily=panel([1.0]*20+[3.0,1.5])
        threshold={"shock_dispersion_iqr_q80_train":2.0}
        events=detect_events(dates,daily,threshold)
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]["compression_ratio"],0.5)
    def test_no_shock_no_event(self):
        dates,daily=panel([1.0]*20+[1.5,1.0])
        self.assertEqual(detect_events(dates,daily,{"shock_dispersion_iqr_q80_train":2.0}),[])
    def test_compression_not_enough_rejected(self):
        dates,daily=panel([1.0]*20+[3.0,2.5])
        self.assertEqual(detect_events(dates,daily,{"shock_dispersion_iqr_q80_train":2.0}),[])
    def test_compression_not_below_prior_median_rejected(self):
        dates,daily=panel([1.0]*20+[3.0,1.1])
        self.assertEqual(detect_events(dates,daily,{"shock_dispersion_iqr_q80_train":2.0}),[])
    def test_missing_cross_section_date_breaks_sequence(self):
        dates,daily=panel([1.0]*20+[3.0,1.0])
        del daily[dates[-2]]
        self.assertEqual(detect_events(dates,daily,{"shock_dispersion_iqr_q80_train":2.0}),[])

if __name__=="__main__":
    unittest.main()
