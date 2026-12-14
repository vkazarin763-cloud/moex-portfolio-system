import unittest
from datetime import datetime, timedelta, timezone

from research_agents.discovery import _daily_trigger, _trade_plan_from_quote, technical_reason, scan_history
from research_agents.filter_outcomes import calculate_forward_outcomes, make_observation_key


class DiscoveryTriggerTests(unittest.TestCase):
    def test_daily_breakout_generates_long_trigger(self):
        bars = []
        for i in range(25):
            close = 100 + i * 0.1
            bars.append({"open": close - .1, "high": close + .2,
                         "low": close - .2, "close": close})
        bars[-1].update({"close": 104, "high": 104.2})
        result = _daily_trigger(bars)
        self.assertEqual(result["direction"], "LONG")
        self.assertEqual(result["trigger"], "D1_20_BAR_BREAKOUT")

    def test_daily_breakdown_generates_short_trigger(self):
        bars = []
        for i in range(25):
            close = 100 - i * .1
            bars.append({"open": close + .1, "high": close + .2,
                         "low": close - .2, "close": close})
        bars[-1].update({"close": 96, "low": 95.8})
        result = _daily_trigger(bars)
        self.assertEqual(result["direction"], "SHORT")
        self.assertEqual(result["trigger"], "D1_20_BAR_BREAKDOWN")

    def test_insufficient_daily_history_has_no_trigger(self):
        self.assertIsNone(_daily_trigger([]))
        self.assertIsNone(_daily_trigger([{"close": 1, "high": 1, "low": 1}] * 21))


class ShadowTradePlanTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
        self.bars = []
        self.daily = []
        for i in range(80):
            stamp = self.now - timedelta(hours=80 - i)
            close = 100.0 + i * 0.03
            self.bars.append({
                "timestamp": stamp.isoformat(),
                "open": close, "high": close + 1.0, "low": close - 1.0, "close": close,
            })
            day_stamp = self.now - timedelta(days=80 - i)
            day_close = 100.0 + i * 0.12
            self.daily.append({
                "timestamp": day_stamp.isoformat(),
                "open": day_close, "high": day_close + 1.5,
                "low": day_close - 1.5, "close": day_close,
            })

    def test_long_plan_uses_market_structure_and_regime_targets(self):
        quote = {
            "observed_at": (self.now - timedelta(minutes=1)).isoformat(),
            "bid": 102.0, "ask": 102.2, "price": 102.1,
        }
        plan = _trade_plan_from_quote(
            self.bars, quote, "LONG", now=self.now, raw_d1=self.daily,
            instrument="SBER@MISX"
        )
        self.assertTrue(plan["available"], plan)
        self.assertEqual(plan["entry"], 102.2)
        self.assertLess(plan["stop"], plan["entry"])
        self.assertEqual(len(plan["targets"]), 3)
        self.assertTrue(plan["targets"][0] < plan["targets"][1] < plan["targets"][2])
        self.assertEqual(plan["approval"], "not_ai_reviewed")
        self.assertIn(plan["market_regime"]["name"], {"strong_trend", "trend", "range", "transition"})
        self.assertEqual(len(plan["target_distance_pct"]), 3)
        self.assertEqual(plan["method"], "market_regime + H1 swing-structure stop + D1 swing/ATR targets")

    def test_short_plan_uses_bid_entry_and_descending_targets(self):
        quote = {
            "observed_at": (self.now - timedelta(minutes=1)).isoformat(),
            "bid": 107.0, "ask": 107.2, "price": 107.1,
        }
        plan = _trade_plan_from_quote(
            self.bars, quote, "SHORT", now=self.now, raw_d1=self.daily,
            instrument="SBER@MISX"
        )
        self.assertTrue(plan["available"], plan)
        self.assertEqual(plan["entry"], 107.0)
        self.assertGreater(plan["stop"], plan["entry"])
        self.assertTrue(plan["targets"][0] > plan["targets"][1] > plan["targets"][2])

    def test_stale_quote_fails_closed(self):
        quote = {
            "observed_at": (self.now - timedelta(minutes=16)).isoformat(),
            "bid": 101.0, "ask": 101.2,
        }
        plan = _trade_plan_from_quote(
            self.bars, quote, "LONG", now=self.now, raw_d1=self.daily
        )
        self.assertFalse(plan["available"])
        self.assertEqual(plan["reason"], "stale_or_future_quote")

    def test_missing_two_sided_quote_fails_closed(self):
        quote = {"observed_at": self.now.isoformat(), "price": 101.0}
        plan = _trade_plan_from_quote(
            self.bars, quote, "LONG", now=self.now, raw_d1=self.daily
        )
        self.assertFalse(plan["available"])
        self.assertEqual(plan["reason"], "quote_missing_bid_ask_or_timestamp")

    def test_missing_daily_history_fails_closed(self):
        quote = {
            "observed_at": (self.now - timedelta(minutes=1)).isoformat(),
            "bid": 102.0, "ask": 102.2,
        }
        plan = _trade_plan_from_quote(self.bars, quote, "LONG", now=self.now)
        self.assertFalse(plan["available"])
        self.assertEqual(plan["reason"], "insufficient_closed_d1_history_for_regime")


    def test_filter_observation_reason_identifies_each_liquidity_failure(self):
        plan = {"available": True}
        self.assertEqual(technical_reason(plan, 20, 1.0, 0.6, 0.5, 15),
                         "spread_missing_or_above_threshold")
        self.assertEqual(technical_reason(plan, 14, 1.0, 0.2, 0.5, 15),
                         "insufficient_active_h1_bars")
        self.assertEqual(technical_reason(plan, 20, None, 0.2, 0.5, 15),
                         "median_h1_volume_missing_or_zero")
        self.assertEqual(technical_reason({"available": False, "reason": "stale_quote"},
                                          20, 1.0, None, 0.5, 15), "stale_quote")



class FilterForwardOutcomeTests(unittest.TestCase):
    def setUp(self):
        self.observed = datetime(2026, 12, 14, 10, tzinfo=timezone.utc)
        self.observation = {
            "symbol": "TEST@MISX",
            "direction": "LONG",
            "trigger": "D1_20_BAR_BREAKOUT",
            "observed_h1_at": self.observed.isoformat(),
            "reference_price": 100.0,
        }

    def _bars(self, count):
        return [
            {
                "timestamp": self.observed + timedelta(hours=i + 1),
                "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0,
            }
            for i in range(count)
        ]

    def test_long_outcomes_are_measured_only_after_observation(self):
        outcomes, completed = calculate_forward_outcomes(self.observation, self._bars(4))
        self.assertEqual(completed, [1, 4])
        self.assertAlmostEqual(outcomes["1"]["close_return_pct"], 1.0)
        self.assertAlmostEqual(outcomes["1"]["max_favorable_pct"], 2.0)
        self.assertAlmostEqual(outcomes["1"]["max_adverse_pct"], 1.0)
        self.assertEqual(outcomes["4"]["h1_bars"], 4)

    def test_short_outcomes_reverse_directional_returns(self):
        observation = {**self.observation, "direction": "SHORT"}
        outcomes, completed = calculate_forward_outcomes(observation, self._bars(1))
        self.assertEqual(completed, [1])
        self.assertLess(outcomes["1"]["close_return_pct"], 0)
        self.assertAlmostEqual(outcomes["1"]["max_favorable_pct"], 1.0)
        self.assertAlmostEqual(outcomes["1"]["max_adverse_pct"], 2.0)

    def test_no_future_closed_bars_produces_no_outcome(self):
        outcomes, completed = calculate_forward_outcomes(self.observation, [])
        self.assertEqual(outcomes, {})
        self.assertEqual(completed, [])

    def test_observation_key_is_stable_and_distinguishes_h1_candle(self):
        first = make_observation_key(self.observation)
        self.assertEqual(first, make_observation_key(dict(self.observation)))
        changed = {**self.observation, "observed_h1_at": (self.observed + timedelta(hours=1)).isoformat()}
        self.assertNotEqual(first, make_observation_key(changed))


class StagedHistoryDiscoveryTests(unittest.TestCase):
    def test_no_daily_trigger_skips_h1_and_quote_requests(self):
        now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
        daily = []
        for i in range(60):
            stamp = now - timedelta(days=60 - i)
            daily.append({
                "timestamp": stamp.isoformat(),
                "open": 100.0, "high": 101.0, "low": 99.0,
                "close": 100.0, "volume": 1000,
            })

        class DailyOnlyClient:
            def __init__(self):
                self.calls = []

            def historical_bars(self, symbol, timeframe, start, end):
                self.calls.append(timeframe)
                if timeframe != "TIME_FRAME_D":
                    raise AssertionError("H1 must not be fetched without a D1 trigger")
                return daily

            def latest_quote(self, symbol):
                raise AssertionError("quote must not be fetched without an H1-qualified candidate")

        client = DailyOnlyClient()
        report = scan_history(
            client, [{"symbol": "TEST@MISX", "instrument_type": "stock"}],
            now=now, budget_seconds=5, request_spacing_seconds=0,
        )
        self.assertEqual(client.calls, ["TIME_FRAME_D"])
        self.assertEqual(report["request_counts"]["d1_history"], 1)
        self.assertEqual(report["request_counts"]["h1_history"], 0)
        self.assertEqual(report["request_counts"]["quotes"], 0)
        self.assertEqual(report["filter_stage_counts"]["no_d1_trigger"], 1)
        self.assertEqual(report["scan_strategy"], "D1_FIRST_THEN_H1_ON_DAILY_TRIGGER")


class InstrumentStoplistDiscoveryTests(unittest.TestCase):
    def test_quarantined_symbols_are_skipped_and_rotation_slots_advance(self):
        class NeverCalledClient:
            def historical_bars(self, *args, **kwargs):
                raise AssertionError("quarantined instrument must not request history")

        report = scan_history(
            NeverCalledClient(),
            [{"symbol": "BLOCKED@MISX", "instrument_type": "stock"},
             {"symbol": "ALLOWED@MISX", "instrument_type": "stock"}],
            budget_seconds=5,
            blocked_instruments=[{"symbol": "BLOCKED@MISX", "status": "quarantine"}],
        )
        self.assertEqual(report["filter_stage_counts"]["stoplist_skipped"], 1)
        self.assertEqual(report["universe_slots_consumed"], 2)
        self.assertEqual(report["instruments_scanned"], 1)


if __name__ == "__main__":
    unittest.main()
