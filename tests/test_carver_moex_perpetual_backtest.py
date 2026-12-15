import unittest
import math

from research.carver_moex.strategy_backtest_perpetuals import (
    contract_values,
    build_carver_ewmac_forecast_history,
    _sell_fee_rub,
    _metrics,
    run_perpetual_backtest,
)


class PerpetualBacktestTests(unittest.TestCase):
    def test_contract_values_use_moex_min_step_and_step_price(self):
        values = contract_values({"MINSTEP": 0.001, "STEPPRICE": 1.0, "LOTVOLUME": 1000})
        self.assertEqual(values["point_value_rub"], 1000.0)
        self.assertEqual(values["tick_value_rub"], 1.0)
        self.assertEqual(values["lot_volume"], 1000.0)

    def test_finam_fee_is_sell_side_turnover_only(self):
        self.assertAlmostEqual(_sell_fee_rub(12.394, 1, 1000), 9.9152)
        self.assertEqual(_sell_fee_rub(12.394, 0, 1000), 0.0)

    def test_backtest_has_full_and_oos_results_for_all_cost_scenarios(self):
        bars = []
        price = 100.0
        for i in range(140):
            price += 0.4 if (i // 12) % 2 == 0 else -0.15
            bars.append({
                "begin": f"2025-01-{(i % 28) + 1:02d} 00:00:00",
                "open": price, "high": price + 1, "low": price - 1,
                "close": price, "volume": 1000,
            })
        # Use unique ascending dates for a compact deterministic test series.
        from datetime import date, timedelta
        start = date(2025, 1, 1)
        for i, row in enumerate(bars):
            row["begin"] = (start + timedelta(days=i)).isoformat() + " 00:00:00"
        payload = {
            "daily_bars": {"TESTF": bars},
            "metadata": {"TESTF": {"market_security": [{
                "SECID": "TESTF", "BOARDID": "RFUD",
                "MINSTEP": 0.01, "STEPPRICE": 10.0, "LOTVOLUME": 1000,
            }]}},
        }
        report = run_perpetual_backtest(payload)
        self.assertEqual(len(report["results"]), 24)
        self.assertEqual({r["sample"] for r in report["results"]},
                         {"full", "out_of_sample_last_40pct"})
        for cost in (0.5, 1.0, 2.0):
            self.assertEqual(sum(r["cost_ticks_per_side"] == cost for r in report["results"]), 8)

    def test_imoexf_funding_sign_and_lot_multiplier(self):
        bars = [
            {"begin": "2025-01-01", "close": 100.0},
            {"begin": "2025-01-02", "close": 100.0},
            {"begin": "2025-01-03", "close": 100.0},
        ]
        common = dict(
            point_value=1.0, tick_value=1.0, lot_volume=10.0,
            cost_ticks_per_side=0.0, start=1, sample="funding-test",
            funding_by_date={"2025-01-02": 0.5, "2025-01-03": 0.5},
        )
        long_result = _metrics("test", bars, [0, 1, 1], **common)
        short_result = _metrics("test", bars, [0, -1, -1], **common)
        self.assertEqual(long_result["funding_pnl_rub_per_contract"], -5.0)
        self.assertEqual(short_result["funding_pnl_rub_per_contract"], 5.0)
        self.assertEqual(long_result["net_pnl_rub_per_contract"], -5.8)
        self.assertEqual(short_result["net_pnl_rub_per_contract"], 4.2)

    def test_weekend_candles_without_settlement_rows_do_not_create_funding(self):
        bars = [
            {"begin": "2025-01-03", "close": 100.0},
            {"begin": "2025-01-04", "close": 100.0},
            {"begin": "2025-01-05", "close": 100.0},
            {"begin": "2025-01-06", "close": 100.0},
        ]
        result = _metrics(
            "test", bars, [0, 1, 1, 1],
            point_value=1.0, tick_value=1.0, lot_volume=10.0,
            cost_ticks_per_side=0.0, start=1, sample="weekend-test",
            funding_by_date={"2025-01-03": 0.5, "2025-01-06": 0.5},
        )
        self.assertEqual(result["funding_pnl_rub_per_contract"], -5.0)

    def test_backtest_rejects_missing_imoexf_funding_session(self):
        from datetime import date, timedelta
        bars = []
        start = date(2025, 1, 1)
        for i in range(120):
            price = 100.0 + i * 0.1
            bars.append({
                "begin": (start + timedelta(days=i)).isoformat(),
                "open": price, "high": price + 1, "low": price - 1,
                "close": price, "volume": 1000,
            })
        payload = {
            "daily_bars": {"IMOEXF": bars},
            "metadata": {"IMOEXF": {
                "market_security": [{
                    "SECID": "IMOEXF", "BOARDID": "RFUD",
                    "MINSTEP": 0.5, "STEPPRICE": 1.0, "LOTVOLUME": 10,
                }],
                "description": [
                    {"name": "FACEUNIT", "value": "RUB"},
                    {"name": "PERPETUAL_FUTURES", "value": "1"},
                ],
            }},
        }
        funding = {
            "instrument": "IMOEXF", "face_unit": "RUB", "lot_volume": 10,
            "observations": [
                {"date": row["begin"], "swap_rate": 0.5}
                for row in (bars[:-2] + [bars[-1]])
            ],
        }
        with self.assertRaisesRegex(ValueError, "funding coverage incomplete"):
            run_perpetual_backtest(payload, cost_scenarios=(0.0,), funding_payload=funding)

    def test_backtest_marks_imoexf_funding_as_included(self):
        from datetime import date, timedelta
        bars = []
        start = date(2025, 1, 1)
        for i in range(120):
            price = 100.0 + i * 0.1
            bars.append({
                "begin": (start + timedelta(days=i)).isoformat(),
                "open": price, "high": price + 1, "low": price - 1,
                "close": price, "volume": 1000,
            })
        payload = {
            "daily_bars": {"IMOEXF": bars},
            "metadata": {"IMOEXF": {
                "market_security": [{
                    "SECID": "IMOEXF", "BOARDID": "RFUD",
                    "MINSTEP": 0.5, "STEPPRICE": 1.0, "LOTVOLUME": 10,
                }],
                "description": [
                    {"name": "FACEUNIT", "value": "RUB"},
                    {"name": "PERPETUAL_FUTURES", "value": "1"},
                ],
            }},
        }
        funding = {
            "instrument": "IMOEXF",
            "source": "MOEX ISS", "face_unit": "RUB", "lot_volume": 10,
            "observations": [
                {"date": row["begin"], "swap_rate": 0.0}
                for row in bars
            ],
        }
        report = run_perpetual_backtest(
            payload, cost_scenarios=(0.0,), funding_payload=funding
        )
        self.assertEqual(report["status"], "fully_funding_adjusted")
        self.assertTrue(report["instruments"][0]["funding_included"])
        self.assertTrue(all(
            row["funding_pnl_rub_per_contract"] == 0.0
            for row in report["results"]
        ))

    def test_currency_perpetual_funding_uses_verified_face_unit_and_lot(self):
        from datetime import date, timedelta
        bars = []
        start = date(2025, 1, 1)
        for i in range(120):
            price = 12.0 + i * 0.001
            bars.append({
                "begin": (start + timedelta(days=i)).isoformat(),
                "open": price, "high": price + 0.01, "low": price - 0.01,
                "close": price, "volume": 1000,
            })
        payload = {
            "daily_bars": {"CNYRUBF": bars},
            "metadata": {"CNYRUBF": {
                "market_security": [{
                    "SECID": "CNYRUBF", "BOARDID": "RFUD",
                    "MINSTEP": 0.001, "STEPPRICE": 1.0, "LOTVOLUME": 1000,
                }],
                "description": [
                    {"name": "FACEUNIT", "value": "RUB"},
                    {"name": "PERPETUAL_FUTURES", "value": "1"},
                ],
            }},
        }
        funding = {"instruments": {"CNYRUBF": {
            "instrument": "CNYRUBF", "source": "MOEX ISS",
            "face_unit": "CNY", "lot_volume": 1000,
            "observations": [{"date": row["begin"], "swap_rate": 0.01} for row in bars],
        }}}
        report = run_perpetual_backtest(payload, cost_scenarios=(0.0,), funding_payload=funding)
        self.assertTrue(report["instruments"][0]["funding_included"])
        self.assertEqual(report["funding_audit"]["CNYRUBF"]["lot_volume"], 1000)
        self.assertEqual(report["status"], "fully_funding_adjusted")
        self.assertLess(report["results"][0]["funding_pnl_rub_per_contract"], 0)
    def test_rejects_mismatched_metadata_sec_id(self):
        payload = {
            "daily_bars": {"TESTF": [{"begin": f"2025-01-{i:02d}", "close": 100,
                "high": 101, "low": 99, "open": 100, "volume": 1} for i in range(1, 101)]},
            "metadata": {"TESTF": {"market_security": [{
                "SECID": "OTHER", "BOARDID": "RFUD",
                "MINSTEP": 0.01, "STEPPRICE": 10, "LOTVOLUME": 1000,
            }]}},
        }
        with self.assertRaises(ValueError):
            run_perpetual_backtest(payload)



    def test_carver_ewmac_combines_six_forecasts_without_creating_positions(self):
        from datetime import date, timedelta
        bars = []
        start = date(2024, 1, 1)
        for i in range(400):
            close = 100.0 + 0.04 * i + 2.0 * math.sin(i / 11.0) + 0.8 * math.sin(i / 3.7)
            bars.append({"begin": (start + timedelta(days=i)).isoformat(), "close": close})
        report = build_carver_ewmac_forecast_history(bars)
        self.assertEqual(len(report["rule_parameters"]), 6)
        self.assertGreater(report["valid_combined_forecast_days"], 0)
        self.assertFalse(report["positions_generated"])
        self.assertIsNotNone(report["last_combined_forecast"])
        self.assertEqual(set(report["last_rule_forecasts"]), {
            "ewmac_2_8", "ewmac_4_16", "ewmac_8_32",
            "ewmac_16_64", "ewmac_32_128", "ewmac_64_256",
        })
        self.assertLessEqual(abs(report["last_combined_forecast"]), 20.0)

if __name__ == "__main__":
    unittest.main()
