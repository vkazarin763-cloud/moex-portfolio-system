import unittest
from research.autonomous_agent.sberf_cross_validation import CANDIDATES, SBERF_TICK_VALUE_RUB, _execution_cost, _sell_fee

class SberfCrossValidationTests(unittest.TestCase):
    def test_candidate_set_is_frozen(self):
        self.assertEqual(CANDIDATES,("sma_slope_20","price_sma_50","macd_12_26","trend_20","vol_scaled_mom_20"))
    def test_sberf_tick_value_is_one_ruble(self):
        self.assertEqual(SBERF_TICK_VALUE_RUB,1.0)
        self.assertEqual(2*2.0*SBERF_TICK_VALUE_RUB,4.0)
    def test_finam_sell_fee_uses_one_ruble_per_contract_point(self):
        self.assertAlmostEqual(_sell_fee(27712,1),22.1696)
    def test_long_roll_charges_outgoing_sell_and_both_tick_legs(self):
        day="2026-12-11"; indexes={"SRZ6":{day:{"close":27712}},"SRH7":{day:{"close":28100}}}
        row={"is_roll_date":True,"roll":{"outgoing_secid":"SRZ6","incoming_secid":"SRH7"}}
        fee,tick,orders=_execution_cost(1,1,row,indexes,day,2.0)
        self.assertAlmostEqual(fee,22.1696); self.assertAlmostEqual(tick,4.0); self.assertEqual(orders,2)
    def test_short_roll_charges_incoming_short_sale(self):
        day="2026-12-11"; indexes={"SRZ6":{day:{"close":27712}},"SRH7":{day:{"close":28100}}}
        row={"is_roll_date":True,"roll":{"outgoing_secid":"SRZ6","incoming_secid":"SRH7"}}
        fee,tick,orders=_execution_cost(-1,-1,row,indexes,day,1.0)
        self.assertAlmostEqual(fee,22.48); self.assertAlmostEqual(tick,2.0); self.assertEqual(orders,2)
    def test_runner_emits_frozen_grid_for_all_cost_and_roll_scenarios(self):
        from datetime import date,timedelta
        from unittest.mock import patch
        from research.autonomous_agent.sberf_cross_validation import run_sberf_validation
        dates=[date(2025,1,1)+timedelta(days=i) for i in range(220)]
        rows=[]; prices={}
        for i,day in enumerate(dates):
            close=27712.0+i*2.0+(i%9)*1.0
            prices[day]={"close":close}
            rows.append({"adjusted_close":close,"is_roll_date":False,"contract_during_day":"SRH5","active_after_close":"SRH5","roll":None})
        series={"rows":rows,"dates":dates,"indexes":{"SRH5":prices},"first_date":dates[0].isoformat(),"last_date":dates[-1].isoformat()}
        payload={"contracts":[{"secid":"SRH5","expiry_date":"2025-03-20"},{"secid":"SRM5","expiry_date":"2025-06-19"}],"daily_bars":{"SRH5":[],"SRM5":[]}}
        with patch("research.autonomous_agent.sberf_cross_validation.audit_roll_calendar",return_value={"roll_pairs":[]}):
            with patch("research.autonomous_agent.sberf_cross_validation.build_causal_series",return_value=series):
                report=run_sberf_validation(payload)
        self.assertEqual(len(report["results"]),60)
        self.assertEqual(set(x["strategy"] for x in report["results"]),set(CANDIDATES))
        self.assertEqual(set(x["ticks_per_side"] for x in report["results"]),{0.5,1.0,2.0,4.0})
        self.assertEqual(len(report["roll_buffer_scenarios"]),3)

if __name__=="__main__": unittest.main()
