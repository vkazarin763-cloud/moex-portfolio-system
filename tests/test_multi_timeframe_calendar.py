import unittest
from scripts.multi_timeframe_calendar import (
    CalendarError, parse_public_stock_calendar_payload, parse_stock_calendar,
)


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



    def test_public_webpage_calendar_preserves_official_flags(self):
        payload = {"props": {"pageProps": {
            "recursiveComponentContentProps": {
                "0-children-0-children-1": {"initData": {"offDays": {"stock": {
                    "2026": {
                        "2026-01-01": {"tradedate": "2026-01-01", "is_traded": 0, "reason": "H"},
                        "2026-01-02": {"tradedate": "2026-01-02", "is_traded": 1, "reason": "N"},
                        "2026-01-03": {"tradedate": "2026-01-03", "is_traded": 0, "reason": "N"},
                    }
                }}}}
            }
        }}}
        result = parse_public_stock_calendar_payload(payload, "2026-01-01", "2026-01-03")
        self.assertTrue(result["coverage_complete"])
        self.assertEqual(result["reason_counts"], {"H": 1, "N": 2})
        self.assertEqual(result["date_mapping"]["2026-01-02"], "2026-01-02")
        self.assertIsNone(result["date_mapping"]["2026-01-03"])

    def test_public_webpage_weekend_session_is_not_assigned_an_inferred_date(self):
        payload = {"props": {"pageProps": {"initData": {"offDays": {"stock": {
            "2026": {
                "2026-01-17": {"tradedate": "2026-01-17", "is_traded": 1, "reason": "W"},
                "2026-01-19": {"tradedate": "2026-01-19", "is_traded": 1, "reason": "N"}
            }
        }}}}}}
        result = parse_public_stock_calendar_payload(payload, "2026-01-17", "2026-01-17")
        self.assertTrue(result["special_session_mapping_available"])
        self.assertEqual(result["date_mapping"]["2026-01-17"], "2026-01-19")
        self.assertEqual(result["additional_sessions"][0]["trade_session_date"], "2026-01-19")
        self.assertEqual(result["additional_sessions"][0]["reason"], "W")


    def test_public_webpage_additional_session_can_fall_on_a_weekday_holiday(self):
        payload = {"props": {"pageProps": {"initData": {"offDays": {"stock": {
            "2026": {
                "2026-02-23": {"tradedate": "2026-02-23", "is_traded": 1, "reason": "W"},
                "2026-02-24": {"tradedate": "2026-02-24", "is_traded": 1, "reason": "N"}
            }
        }}}}}}
        result = parse_public_stock_calendar_payload(payload, "2026-02-23", "2026-02-23")
        self.assertEqual(result["additional_sessions"][0]["tradedate"], "2026-02-23")
        self.assertEqual(result["date_mapping"]["2026-02-23"], "2026-02-24")


    def test_public_webpage_maps_weekend_session_after_intervening_holiday(self):
        payload = {"props": {"pageProps": {"initData": {"offDays": {"stock": {
            "2026": {
                "2026-05-09": {"tradedate": "2026-05-09", "is_traded": 1, "reason": "W"},
                "2026-05-10": {"tradedate": "2026-05-10", "is_traded": 1, "reason": "W"},
                "2026-05-11": {"tradedate": "2026-05-11", "is_traded": 0, "reason": "H"},
                "2026-05-12": {"tradedate": "2026-05-12", "is_traded": 1, "reason": "N"}
            }
        }}}}}}
        result = parse_public_stock_calendar_payload(payload, "2026-05-09", "2026-05-11")
        self.assertEqual(result["date_mapping"]["2026-05-09"], "2026-05-12")
        self.assertEqual(result["date_mapping"]["2026-05-10"], "2026-05-12")
        self.assertIsNone(result["date_mapping"]["2026-05-11"])


    def test_public_webpage_missing_historical_dates_are_explicitly_unmapped(self):
        payload = {"props": {"pageProps": {"initData": {"offDays": {"stock": {
            "2022": {
                "2022-01-01": {"tradedate": "2022-01-01", "is_traded": 0, "reason": "H"},
                "2022-01-02": {"tradedate": "2022-01-02", "is_traded": 0, "reason": "H"},
            }
        }}}}}}
        result = parse_public_stock_calendar_payload(
            payload, "2021-12-31", "2022-01-02", allow_missing_dates=True
        )
        self.assertFalse(result["coverage_complete"])
        self.assertEqual(result["unmapped_calendar_dates"], 1)
        self.assertIsNone(result["date_mapping"]["2021-12-31"])
        self.assertIsNone(result["date_mapping"]["2022-01-01"])

if __name__ == "__main__":
    unittest.main()
