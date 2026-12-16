import unittest
from datetime import date, timedelta
import math

from research.carver_moex.carver_robustness import (
    RULE_NAMES, RULE_WEIGHT_SCENARIOS, build_rule_weight_sensitivity,
    build_idm_segment_summary, build_rule_weight_subsystem_pnl_sensitivity,
    build_research_readiness,
    build_portfolio_weight_idm_sensitivity,
)


class CarverRobustnessTests(unittest.TestCase):
    """Guard the diagnostic-only robustness report contract."""

    def _reports(self, count=260):
        reports = []
        start = date(2023, 1, 2)
        for secid, shift in (("A", 0.0), ("B", 1.0)):
            history = []
            for i in range(count):
                day = start + timedelta(days=7*i)
                values = {}
                for j, name in enumerate(RULE_NAMES):
                    values[name] = max(-20.0, min(20.0, (i % 31 - 15) * (0.2 + j * 0.08) + shift))
                history.append({"date": day.isoformat(), "rule_forecasts": values})
            reports.append({"secid": secid, "history": history})
        return reports

    def test_scenarios_are_explicit_and_normalized(self):
        self.assertEqual(set(RULE_WEIGHT_SCENARIOS), {"equal", "fast_tilt", "slow_tilt", "short_half_long_half"})
        for weights in RULE_WEIGHT_SCENARIOS.values():
            self.assertAlmostEqual(sum(weights.values()), 1.0)

    def test_rule_sensitivity_produces_diagnostics_only(self):
        result = build_rule_weight_sensitivity(self._reports())
        self.assertFalse(result["positions_generated"])
        self.assertEqual(set(result["instruments"]), {"A", "B"})
        self.assertIn("correlation_vs_equal", result["instruments"]["A"]["fast_tilt"])

    def test_idm_segment_summary(self):
        report = {
            "candidate_weights": {"x": {"A": 0.5, "B": 0.5}},
            "history": [
                {"date": "2025-01-02", "correlation_snapshot_date": "2024-12-31", "smoothed_idm": {"x": 1.2}},
                {"date": "2025-02-02", "correlation_snapshot_date": "2024-12-31", "smoothed_idm": {"x": 1.4}},
            ],
            "latest": {"date": "2025-02-02"},
        }
        result = build_idm_segment_summary(report)
        self.assertEqual(result["segments_by_calendar_year"]["2025"]["x"]["mean"], 1.3)
        self.assertFalse(result["positions_generated"])

    def test_future_data_perturbation_does_not_change_past_pnl(self):
        import copy

        start = date(2025, 1, 2)
        days = []
        day = start
        while len(days) < 180:
            if day.weekday() < 5:
                days.append(day.isoformat())
            day += timedelta(days=1)
        bars, metadata, funding, reports, summaries = {}, {}, {}, [], []
        cutoff = "2025-06-30"
        for instrument_index, secid in enumerate(("A", "B")):
            daily_bars, history, observations = [], [], []
            for i, current in enumerate(days):
                close = 100.0 + instrument_index * 20 + i * 0.03 + 2.0 * math.sin(i / 8.0)
                daily_bars.append({"begin": current, "close": close})
                values = {
                    name: max(-20.0, min(20.0, 6.0 * math.sin(i / (4.0 + j) + instrument_index)))
                    for j, name in enumerate(RULE_NAMES)
                }
                history.append({"date": current, "rule_forecasts": values})
                observations.append({"date": current, "swap_rate": 0.01})
            bars[secid] = daily_bars
            metadata[secid] = {"market_security": [{"STEPPRICE": 1.0, "MINSTEP": 0.01, "LOTVOLUME": 1.0}]}
            funding[secid] = {"instrument": secid, "observations": observations}
            reports.append({"secid": secid, "history": history})
            summaries.append({
                "secid": secid, "out_of_sample_start": days[100],
                "period": {"from": days[0], "to": days[-1]},
            })

        baseline = build_rule_weight_subsystem_pnl_sensitivity(
            {"daily_bars": bars, "metadata": metadata}, funding, summaries, reports
        )
        altered_bars = copy.deepcopy(bars)
        altered_funding = copy.deepcopy(funding)
        altered_reports = copy.deepcopy(reports)
        for secid in ("A", "B"):
            for row in altered_bars[secid]:
                if row["begin"] > cutoff:
                    row["close"] *= 1.8
            for row in altered_funding[secid]["observations"]:
                if row["date"] > cutoff:
                    row["swap_rate"] = -0.75
            for row in altered_reports[("A", "B").index(secid)]["history"]:
                if row["date"] > cutoff:
                    for name in RULE_NAMES:
                        row["rule_forecasts"][name] *= -1.0

        perturbed = build_rule_weight_subsystem_pnl_sensitivity(
            {"daily_bars": altered_bars, "metadata": metadata},
            altered_funding, summaries, altered_reports,
        )
        for label in RULE_WEIGHT_SCENARIOS:
            for secid in ("A", "B"):
                # Compare complete half-year segments ending before the perturbation.
                base_rows = baseline["scenarios"][label]["instruments"][secid]["six_month_segments"]
                changed_rows = perturbed["scenarios"][label]["instruments"][secid]["six_month_segments"]
                for segment, summary in base_rows.items():
                    if summary["to"] <= cutoff:
                        self.assertEqual(summary, changed_rows[segment])



    def test_research_readiness_checks_official_funding_date_coverage(self):
        market = {
            "daily_bars": {
                "A": [
                    {"begin": "2023-01-02 00:00:00", "close": 100.0},
                    {"begin": "2023-01-06 00:00:00", "close": 101.0},
                    {"begin": "2023-01-07 00:00:00", "close": 101.5},
                    {"begin": "2023-01-08 00:00:00", "close": 101.7},
                    {"begin": "2023-01-09 00:00:00", "close": 101.8},
                    {"begin": "2023-01-10 00:00:00", "close": 102.0},
                ]
            }
        }
        funding = {
            "A": {
                "observations": [
                    {"date": "2023-01-06", "swap_rate": 0.1},
                    {"date": "2023-01-10", "swap_rate": -0.1},
                ]
            }
        }
        result = build_research_readiness(market, funding)
        self.assertTrue(result["official_funding_coverage_pass"])
        self.assertEqual(result["funding_coverage"]["A"]["coverage_pct"], 100.0)
        self.assertEqual(result["funding_coverage"]["A"]["expected_weekday_candle_dates_within_funding_window"], 3)
        self.assertEqual(result["funding_coverage"]["A"]["missing_funding_dates"], ["2023-01-09"])
        self.assertEqual(
            result["funding_coverage"]["A"]["weekend_candle_dates_excluded_as_non_settlement"],
            ["2023-01-07", "2023-01-08"],
        )
        self.assertFalse(result["historical_execution_costs_complete"])
        self.assertFalse(result["trading_authorized"])

        funding["A"]["observations"].insert(1, {"date": "2023-01-09", "swap_rate": 0.05})
        complete = build_research_readiness(market, funding)
        self.assertTrue(complete["official_funding_coverage_pass"])
        self.assertEqual(complete["funding_coverage"]["A"]["coverage_pct"], 100.0)

    def test_research_readiness_flags_duplicate_and_null_funding_rows(self):
        market = {"daily_bars": {"A": [{"begin": "2023-01-03", "close": 100.0}]}}
        funding = {
            "A": {
                "observations": [
                    {"date": "2023-01-03", "swap_rate": 0.1},
                    {"date": "2023-01-03", "swap_rate": None},
                ]
            }
        }
        result = build_research_readiness(market, funding)
        self.assertFalse(result["official_funding_coverage_pass"])
        self.assertEqual(result["funding_coverage"]["A"]["duplicate_funding_date_count"], 1)
        self.assertEqual(result["funding_coverage"]["A"]["null_swap_rate_dates"], ["2023-01-03"])

    def test_portfolio_weight_idm_sensitivity_is_diagnostic_only(self):
        dates = ["2025-01-02", "2025-01-03", "2025-01-06"]
        scenario_report = {
            "status": "research_diagnostic_only",
            "out_of_sample_common_start": dates[1],
            "scenarios": {
                label: {
                    "instruments": {
                        secid: {
                            "daily_history": [
                                {"date": day, "net_pnl_rub_per_1rub_daily_target": float(i + offset)}
                                for i, (day, offset) in enumerate(zip(dates, offsets))
                            ]
                        }
                        for secid, offsets in {
                            "IMOEXF": [1.0, 0.5, -0.5],
                            "CNYRUBF": [-0.5, 0.2, 0.3],
                            "USDRUBF": [0.2, -0.1, 0.4],
                        }.items()
                    }
                }
                for label in RULE_WEIGHT_SCENARIOS
            },
        }
        candidate_labels = ["50/25/25", "33.3/33.3/33.3", "40/30/30", "60/20/20", "25/37.5/37.5"]
        idm_report = {
            "carver_weekly_instrument_correlation_net": {
                "history": [
                    {"date": day, "smoothed_idm": {label: 1.2 for label in candidate_labels}}
                    for day in dates
                ]
            }
        }
        result = build_portfolio_weight_idm_sensitivity(scenario_report, idm_report)
        self.assertFalse(result["positions_generated"])
        self.assertFalse(result["candidate_weights_are_approved"])
        self.assertEqual(set(result["rule_weight_scenarios"]), set(RULE_WEIGHT_SCENARIOS))
        self.assertEqual(
            result["rule_weight_scenarios"]["equal"]["50/25/25"]["out_of_sample"]["observations"],
            2,
        )


    def test_portfolio_report_includes_calendar_half_year_segments(self):
        dates = ["2025-01-02", "2025-06-30", "2025-07-01", "2025-12-30"]
        instruments = {
            "IMOEXF": [1.0, -0.5, 0.25, 0.5],
            "CNYRUBF": [0.5, 0.25, -0.25, 0.5],
            "USDRUBF": [-0.25, 0.5, 0.5, -0.25],
        }
        scenario_report = {
            "status": "research_diagnostic_only",
            "out_of_sample_common_start": "2025-07-01",
            "scenarios": {
                label: {
                    "instruments": {
                        secid: {
                            "daily_history": [
                                {"date": day, "net_pnl_rub_per_1rub_daily_target": value}
                                for day, value in zip(dates, values)
                            ]
                        }
                        for secid, values in instruments.items()
                    }
                }
                for label in RULE_WEIGHT_SCENARIOS
            },
        }
        labels = ["50/25/25", "33.3/33.3/33.3", "40/30/30", "60/20/20", "25/37.5/37.5"]
        idm_report = {
            "carver_weekly_instrument_correlation_net": {
                "history": [
                    {"date": day, "smoothed_idm": {label: 1.2 for label in labels}}
                    for day in dates
                ]
            }
        }
        result = build_portfolio_weight_idm_sensitivity(scenario_report, idm_report)
        for rule_label in RULE_WEIGHT_SCENARIOS:
            for weight_label in labels:
                segments = result["rule_weight_scenarios"][rule_label][weight_label]["six_month_segments"]
                self.assertEqual(set(segments), {"2025-H1", "2025-H2"})
                self.assertEqual(segments["2025-H1"]["full"]["observations"], 2)
                self.assertIsNone(segments["2025-H1"]["out_of_sample"])
                self.assertEqual(segments["2025-H2"]["full"]["observations"], 2)
                self.assertEqual(segments["2025-H2"]["out_of_sample"]["observations"], 2)
                for segment in segments.values():
                    for sample in (segment["full"], segment["out_of_sample"]):
                        if sample is None:
                            continue
                        self.assertIsNotNone(sample["total"])
                        self.assertIsNotNone(sample["daily_stdev"])
                        self.assertIsNotNone(sample["sharpe"])
                        self.assertIsNotNone(sample["max_drawdown"])


    def test_rolling_window_diagnostics_use_monthly_endpoints_and_oos_only(self):
        from research.carver_moex.carver_robustness import _rolling_window_diagnostics

        history = []
        day = date(2024, 1, 1)
        while day <= date(2025, 12, 31):
            if day.weekday() < 5:
                history.append({
                    "date": day.isoformat(),
                    "value": 1.0 if day.month % 2 == 0 else -0.5,
                })
            day += timedelta(days=1)
        result = _rolling_window_diagnostics(history, "value", oos_start="2025-01-01")
        three = result["windows"]["3m"]
        six = result["windows"]["6m"]
        self.assertGreater(three["all_history"]["window_count"], 12)
        self.assertGreater(six["all_history"]["window_count"], 12)
        self.assertTrue(all(row["from"] >= "2025-01-01" for row in three["out_of_sample_windows"]))
        self.assertTrue(all(row["from"] >= "2025-01-01" for row in six["out_of_sample_windows"]))
        self.assertEqual(len(three["windows"]), three["all_history"]["window_count"])
        self.assertIn("worst_window_max_drawdown", six["out_of_sample"])

    def test_market_regime_summary_groups_calendar_years_and_oos(self):
        from research.carver_moex.carver_robustness import _market_regime_pnl_summary

        history = [
            {"date": "2024-12-30", "net": 1.0},
            {"date": "2025-01-02", "net": -2.0},
            {"date": "2025-09-22", "net": 3.0},
            {"date": "2026-01-05", "net": 4.0},
        ]
        regimes = {
            "2024-12-30": "range",
            "2025-01-02": "trend",
            "2025-09-22": "range",
            "2026-01-05": "high_volatility",
        }
        full = _market_regime_pnl_summary(history, regimes, "net")
        self.assertEqual(full["by_calendar_year"]["2024"]["range"]["total"], 1.0)
        self.assertEqual(full["by_calendar_year"]["2025"]["trend"]["total"], -2.0)
        oos = _market_regime_pnl_summary(history, regimes, "net", start_date="2025-09-19")
        self.assertEqual(oos["by_calendar_year"]["2025"]["range"]["total"], 3.0)
        self.assertNotIn("2024", oos["by_calendar_year"])
        self.assertEqual(oos["by_calendar_year"]["2026"]["high_volatility"]["observations"], 1)

    def test_market_regime_labels_are_prior_only(self):
        from research.carver_moex.carver_robustness import _market_regime_labels

        bars = []
        price = 100.0
        start = date(2023, 1, 2)
        for i in range(430):
            # A deterministic mixture of quiet drift and a later volatile segment.
            if i < 250:
                change = 0.001 + 0.004 * math.sin(i / 5.0)
            else:
                change = 0.002 + 0.025 * math.sin(i * 1.7)
            price *= math.exp(change)
            bars.append({"begin": (start + timedelta(days=i)).isoformat(), "close": price})

        baseline = _market_regime_labels(bars)
        cutoff_index = 320
        altered = [dict(row) for row in bars]
        for i in range(cutoff_index, len(altered)):
            altered[i]["close"] *= 1.7
        perturbed = _market_regime_labels(altered)
        cutoff_day = bars[cutoff_index]["begin"]
        self.assertEqual(
            {day: regime for day, regime in baseline.items() if day <= cutoff_day},
            {day: regime for day, regime in perturbed.items() if day <= cutoff_day},
        )
        self.assertTrue(baseline)
        self.assertTrue(set(baseline.values()).issubset({"trend", "range", "high_volatility"}))

    def test_scenario_specific_normalized_subsystem_pnl(self):
        start = date(2025, 1, 2)
        days = []
        day = start
        while len(days) < 180:
            if day.weekday() < 5:
                days.append(day.isoformat())
            day += timedelta(days=1)
        bars, metadata, funding, reports, summaries = {}, {}, {}, [], []
        for instrument_index, secid in enumerate(("A", "B")):
            daily_bars = []
            history = []
            observations = []
            for i, day in enumerate(days):
                close = 100.0 + instrument_index * 20 + i * (0.05 if instrument_index == 0 else -0.02) + 2.0 * math.sin(i / 7.0 + instrument_index)
                daily_bars.append({"begin": day, "close": close})
                values = {
                    name: max(-20.0, min(20.0, 5.0 * math.sin(i / (3.0 + j) + instrument_index * 0.3)))
                    for j, name in enumerate(RULE_NAMES)
                }
                history.append({"date": day, "rule_forecasts": values})
                observations.append({"date": day, "swap_rate": 0.01})
            bars[secid] = daily_bars
            metadata[secid] = {"market_security": [{"STEPPRICE": 1.0, "MINSTEP": 0.01, "LOTVOLUME": 1.0}]}
            funding[secid] = {"instrument": secid, "observations": observations}
            reports.append({"secid": secid, "history": history})
            summaries.append({
                "secid": secid,
                "out_of_sample_start": days[120],
                "period": {"from": days[0], "to": days[-1]},
            })
        result = build_rule_weight_subsystem_pnl_sensitivity(
            {"daily_bars": bars, "metadata": metadata}, funding, summaries, reports
        )
        self.assertFalse(result["positions_generated"])
        self.assertEqual(set(result["scenarios"]), set(RULE_WEIGHT_SCENARIOS))
        for scenario in result["scenarios"].values():
            self.assertGreater(scenario["instruments"]["A"]["full"]["observations"], 0)
            self.assertGreater(scenario["instruments"]["B"]["out_of_sample"]["observations"], 0)
            segments = scenario["instruments"]["A"]["six_month_segments"]
            self.assertIn("2025-H1", segments)
            self.assertIn("2025-H2", segments)
            self.assertGreater(segments["2025-H1"]["full"]["observations"], 0)
            self.assertIsNotNone(segments["2025-H2"]["out_of_sample"])


if __name__ == "__main__":
    unittest.main()
