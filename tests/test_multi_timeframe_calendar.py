import unittest
from scripts.multi_timeframe_calendar import CalendarError, parse_stock_calendar


def payload(rows):
    return {"off_days": {
        "columns": ["tradedate", "is_traded", "trade_session_date", "reason"],
        "data": rows,
    }}


class StockCalendarTests(unittest.TestCase):
    def test_weekend_session_uses_exchange_supplied_next_trading_date(self):
        result = parse_stock_calendar(payload([
            ["2026-11-28", 0, "2026-11-30", "W"],
            ["2026-11-29", 0, "2026-11-30", "W"],
            ["2026-11-30", 1, None, "N"],
        ]))
        self.assertEqual(result["date_mapping"]["2026-11-28"], "2026-11-30")
        self.assertEqual(result["date_mapping"]["2026-11-29"], "2026-11-30")
        self.assertEqual(result["date_mapping"]["2026-11-30"], "2026-11-30")
        self.assertEqual(result["reason_counts"], {"N": 1, "W": 2})

    def test_weekend_after_holiday_maps_to_calendar_supplied_date(self):
        result = parse_stock_calendar(payload([
            ["2026-05-09", 0, "2026-05-12", "W"],
            ["2026-05-10", 0, "2026-05-12", "W"],
            ["2026-05-11", 0, None, "H"],
            ["2026-05-12", 1, None, "N"],
        ]))
        self.assertEqual(result["date_mapping"]["2026-05-09"], "2026-05-12")
        self.assertEqual(result["date_mapping"]["2026-05-10"], "2026-05-12")
        self.assertIsNone(result["date_mapping"]["2026-05-11"])

    def test_transferred_working_weekend_maps_to_itself(self):
        result = parse_stock_calendar(payload([
            ["2026-06-12", 1, None, "T"],
        ]))
        self.assertEqual(result["date_mapping"]["2026-06-12"], "2026-06-12")

    def test_missing_weekend_session_date_is_rejected(self):
        with self.assertRaises(CalendarError):
            parse_stock_calendar(payload([["2026-11-28", 0, None, "W"]]))

    def test_duplicate_calendar_date_is_rejected(self):
        with self.assertRaises(CalendarError):
            parse_stock_calendar(payload([
                ["2026-11-30", 1, None, "N"],
                ["2026-11-30", 1, None, "N"],
            ]))

    def test_unknown_reason_is_rejected(self):
        with self.assertRaises(CalendarError):
            parse_stock_calendar(payload([["2026-11-30", 1, None, "X"]]))

    def test_weekend_mapping_must_be_forward(self):
        with self.assertRaises(CalendarError):
            parse_stock_calendar(payload([["2026-11-28", 0, "2026-11-27", "W"]]))


if __name__ == "__main__":
    unittest.main()
