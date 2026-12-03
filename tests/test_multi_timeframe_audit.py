import csv
import json
import tempfile
import unittest
from pathlib import Path

from scripts import multi_timeframe_audit as audit


def write_candles(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["begin", "open", "high", "low", "close", "volume"])
        writer.writeheader()
        writer.writerows(rows)


def candle(day, opening=10, high=12, low=9, close=11, volume=100, hour="00:00:00"):
    return {
        "begin": f"{day} {hour}", "open": opening, "high": high,
        "low": low, "close": close, "volume": volume,
    }


class MultiTimeframeAuditTests(unittest.TestCase):
    def test_read_candles_counts_invalid_and_duplicates(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "SBER_daily.csv"
            write_candles(path, [
                candle("2026-01-05"),
                candle("2026-01-05"),
                candle("2026-01-06", low=13),
                candle("2026-01-07"),
            ])
            rows, meta = audit.read_candles(path)
            self.assertEqual(meta["raw_count"], 4)
            self.assertEqual(meta["valid_count"], 3)
            self.assertEqual(meta["invalid_rows"], 1)
            self.assertEqual(meta["duplicate_timestamps"], 1)

    def test_audit_flags_daily_session_without_hourly_candle(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audit._REPORT_CACHE = {
                "instruments": [{
                    "symbol": "SBER",
                    "hourly_sample": {"valid_candle_count": 1},
                    "daily_sample": {"valid_candle_count": 2},
                }]
            }
            write_candles(root / "SBER_daily.csv", [
                candle("2026-01-05"), candle("2026-01-06"),
            ])
            write_candles(root / "SBER_hourly.csv", [
                candle("2026-01-05", hour="10:00:00"),
            ])
            result = audit.audit_symbol("SBER", root, "2026-01-01", "2026-01-31")
            self.assertEqual(result["status"], "missing_hourly_session")
            self.assertEqual(
                result["hourly_daily_alignment"]["daily_sessions_without_hourly_candles"],
                ["2026-01-06"],
            )

    def test_run_audit_checks_metadata_and_writes_derived_bars(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reports = root / "reports"
            candles_dir = reports / "multi_timeframe_candles"
            dates = [
                "2026-01-05", "2026-01-06", "2026-01-07",
                "2026-02-02", "2026-02-03", "2026-03-02",
                "2026-03-03", "2026-04-01",
            ]
            daily_rows = [candle(day) for day in dates]
            hourly_rows = [
                candle(day, hour="10:00:00") for day in dates
            ]
            write_candles(candles_dir / "SBER_daily.csv", daily_rows)
            write_candles(candles_dir / "SBER_hourly.csv", hourly_rows)
            probe = {
                "run_date": "2026-04-02",
                "source": "MOEX ISS",
                "requested_window": {"from": "2026-01-01", "till": "2026-04-02", "calendar_days": 91},
                "selection": {"probed": 1, "probe_limit": 40},
                "instruments": [{
                    "symbol": "SBER",
                    "hourly_sample": {"valid_candle_count": len(hourly_rows)},
                    "daily_sample": {"valid_candle_count": len(daily_rows)},
                }],
            }
            probe_path = reports / "multi_timeframe_data_probe.json"
            reports.mkdir(parents=True, exist_ok=True)
            probe_path.write_text(json.dumps(probe), encoding="utf-8")
            (reports / "moex_stock_calendar.json").write_text(json.dumps({
                "coverage_complete": True,
                "source": "MOEX official public trading calendar webpage /ru/tradingcalendar",
                "additional_session_mapping_rule": "reason=W maps to next ordinary reason=N session",
                "date_mapping": {day: day for day in dates},
            }), encoding="utf-8")
            result = audit.run_audit(probe_path, candles_dir, reports)
            self.assertEqual(result["summary"]["instrument_count"], 1)
            self.assertEqual(result["summary"]["status_ok"], 1)
            self.assertEqual(result["summary"]["daily_valid_candles"], len(daily_rows))
            self.assertEqual(result["summary"]["hourly_valid_candles"], len(hourly_rows))
            self.assertFalse(result["weekly_monthly_ready_for_backtest"])
            self.assertTrue(result["weekend_session_attribution_verified"])
            self.assertIn("CALENDAR_NORMALIZED", result["method"]["weekly_monthly_readiness"])
            self.assertTrue((reports / "multi_timeframe_data_audit.json").exists())
            self.assertTrue((reports / "multi_timeframe_data_audit.csv").exists())
            self.assertTrue((candles_dir / "SBER_weekly.csv").exists())
            self.assertTrue((candles_dir / "SBER_monthly.csv").exists())


    def test_additional_session_rows_merge_into_official_regular_session(self):
        rows = [
            {"begin": "2026-01-17 10:00:00", "date": "2026-01-17",
             "open": 10.0, "high": 12.0, "low": 9.0, "close": 11.0, "volume": 50.0},
            {"begin": "2026-01-19 10:00:00", "date": "2026-01-19",
             "open": 11.0, "high": 13.0, "low": 10.0, "close": 12.0, "volume": 70.0},
        ]
        normalized, count = audit._apply_session_mapping(
            rows, {"2026-01-17": "2026-01-19"}
        )
        merged = audit._merge_daily_session_rows(normalized)
        self.assertEqual(count, 1)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["date"], "2026-01-19")
        self.assertEqual(merged[0]["open"], 10.0)
        self.assertEqual(merged[0]["high"], 13.0)
        self.assertEqual(merged[0]["low"], 9.0)
        self.assertEqual(merged[0]["close"], 12.0)
        self.assertEqual(merged[0]["volume"], 120.0)
        self.assertEqual(merged[0]["source_rows_merged"], 2)
        self.assertEqual(merged[0]["source_dates"], ["2026-01-17", "2026-01-19"])
        self.assertEqual(merged[0]["source_begins"], [
            "2026-01-17 10:00:00", "2026-01-19 10:00:00"
        ])

    def test_weekly_and_monthly_bars_use_normalized_daily_sessions(self):
        rows = [
            {"begin": "2026-01-16 10:00:00", "date": "2026-01-16",
             "open": 20.0, "high": 22.0, "low": 19.0, "close": 21.0, "volume": 30.0},
            {"begin": "2026-01-17 10:00:00", "date": "2026-01-17",
             "open": 21.0, "high": 24.0, "low": 20.0, "close": 23.0, "volume": 40.0},
            {"begin": "2026-01-19 10:00:00", "date": "2026-01-19",
             "open": 23.0, "high": 25.0, "low": 22.0, "close": 24.0, "volume": 50.0},
            {"begin": "2026-01-20 10:00:00", "date": "2026-01-20",
             "open": 24.0, "high": 26.0, "low": 23.0, "close": 25.0, "volume": 60.0},
        ]
        normalized, count = audit._apply_session_mapping(
            rows, {"2026-01-16": "2026-01-16", "2026-01-17": "2026-01-19",
                   "2026-01-19": "2026-01-19", "2026-01-20": "2026-01-20"},
            require_complete_mapping=True,
        )
        merged = audit._merge_daily_session_rows(normalized)
        weekly = audit.aggregate_daily_bars(
            merged, "weekly", as_of="2026-02-01", exclude_incomplete=True
        )
        monthly = audit.aggregate_daily_bars(
            merged, "monthly", as_of="2026-02-01", exclude_incomplete=True
        )
        self.assertEqual(count, 1)
        self.assertEqual(len(merged), 3)
        self.assertEqual(len(weekly), 2)
        second_week = next(row for row in weekly if row["period"] == "2026-01-19")
        self.assertEqual(second_week["open"], 21.0)
        self.assertEqual(second_week["high"], 26.0)
        self.assertEqual(second_week["low"], 20.0)
        self.assertEqual(second_week["close"], 25.0)
        self.assertEqual(second_week["volume"], 150.0)
        self.assertEqual(len(monthly), 1)
        self.assertEqual(monthly[0]["open"], 20.0)
        self.assertEqual(monthly[0]["high"], 26.0)
        self.assertEqual(monthly[0]["low"], 19.0)
        self.assertEqual(monthly[0]["close"], 25.0)
        self.assertEqual(monthly[0]["volume"], 180.0)

    def test_calendar_mapping_must_cover_every_candle_date(self):
        rows = [{
            "begin": "2026-01-17 10:00:00", "date": "2026-01-17",
            "open": 10.0, "high": 12.0, "low": 9.0, "close": 11.0, "volume": 1.0,
        }]
        with self.assertRaisesRegex(ValueError, "does not cover candle date"):
            audit._apply_session_mapping(rows, {}, require_complete_mapping=True)
        with self.assertRaisesRegex(ValueError, "no trading-session attribution"):
            audit._apply_session_mapping(
                rows, {"2026-01-17": None}, require_complete_mapping=True
            )

    def test_missing_csv_is_not_treated_as_zero_quality_success(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audit._REPORT_CACHE = {
                "instruments": [{
                    "symbol": "SBER",
                    "hourly_sample": {"valid_candle_count": 0},
                    "daily_sample": {"valid_candle_count": 1},
                }]
            }
            write_candles(root / "SBER_daily.csv", [candle("2026-01-05")])
            result = audit.audit_symbol("SBER", root, "2026-01-01", "2026-01-31")
            self.assertEqual(result["status"], "missing_csv")
            self.assertFalse(result["hourly"]["file_exists"])


if __name__ == "__main__":
    unittest.main()
