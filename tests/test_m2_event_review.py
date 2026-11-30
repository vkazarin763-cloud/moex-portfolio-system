import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from m2_event_review import event_windows


class EventWindowTests(unittest.TestCase):
    def test_includes_event_and_previous_date_with_padding(self):
        report = {"instruments": [{"symbol": "RBCM", "events": [{
            "date": "2024-12-09", "previous_date": "2024-07-26",
            "reason": "large_close_move"
        }]}]}
        windows = event_windows(report)
        self.assertEqual(len(windows), 1)
        self.assertEqual(windows[0]["symbol"], "RBCM")
        self.assertEqual(windows[0]["from"], "2024-07-23")
        self.assertEqual(windows[0]["till"], "2024-12-12")

    def test_intraday_event_window(self):
        report = {"instruments": [{"symbol": "BELU", "events": [{
            "date": "2024-08-22", "reason": "large_intraday_range"
        }]}]}
        self.assertEqual(event_windows(report)[0]["from"], "2024-08-19")
        self.assertEqual(event_windows(report)[0]["till"], "2024-08-25")

    def test_empty_report(self):
        self.assertEqual(event_windows({"instruments": []}), [])


if __name__ == "__main__":
    unittest.main()
