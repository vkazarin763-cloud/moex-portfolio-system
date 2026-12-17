import unittest
from research.autonomous_agent.mix_cross_validation import CANDIDATES, MIX_TICK_VALUE_RUB, _execution_cost, _sell_fee

class MixCrossValidationTests(unittest.TestCase):
    def test_candidate_set_is_frozen(self):
        self.assertEqual(CANDIDATES,("sma_slope_20","price_sma_50","macd_12_26","trend_20","vol_scaled_mom_20"))
    def test_mix_tick_value_is_not_si_tick_value(self):
        self.assertEqual(MIX_TICK_VALUE_RUB,25.0)
        self.assertEqual(2*2.0*MIX_TICK_VALUE_RUB,100.0)
    def test_finam_sell_fee_uses_one_ruble_per_index_point(self):
        self.assertAlmostEqual(_sell_fee(200000,1),160.0)
    def test_long_roll_charges_outgoing_sell_and_both_tick_legs(self):
        day="2026-12-11"; indexes={"MXZ6":{day:{"close":220000}},"MXH7":{day:{"close":228000}}}
        row={"is_roll_date":True,"roll":{"outgoing_secid":"MXZ6","incoming_secid":"MXH7"}}
        fee,tick,orders=_execution_cost(1,1,row,indexes,day,2.0)
        self.assertAlmostEqual(fee,176.0); self.assertAlmostEqual(tick,100.0); self.assertEqual(orders,2)
    def test_short_roll_charges_incoming_short_sale(self):
        day="2026-12-11"; indexes={"MXZ6":{day:{"close":220000}},"MXH7":{day:{"close":228000}}}
        row={"is_roll_date":True,"roll":{"outgoing_secid":"MXZ6","incoming_secid":"MXH7"}}
        fee,tick,orders=_execution_cost(-1,-1,row,indexes,day,1.0)
        self.assertAlmostEqual(fee,182.4); self.assertAlmostEqual(tick,50.0); self.assertEqual(orders,2)
if __name__=="__main__": unittest.main()
