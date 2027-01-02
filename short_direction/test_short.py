import unittest
from datetime import datetime,timedelta,timezone
from model import labels,baseline,scenario

class Checks(unittest.TestCase):
    def setUp(self):
        now=datetime(2026,12,30,16,tzinfo=timezone.utc)
        self.at=now.isoformat()
        times=[(now-timedelta(days=i)).isoformat() for i in range(20,-1,-1)]
        p=dict(calendar=times,actions_reconciled=True,basis="RUB_gross_total_return")
        for k,v in zip(("stock","index","sector"),(80,95,98)):
            p[k]=[dict(close=t,known=t,level=100 if t!=self.at else v) for t in times]
        self.x=dict(identity_verified=True,point_in_time_member=True,panel=p,
            filing=dict(period_end=times[0],published=times[5],known=times[6],comparable=True,
                        route="industrial",operating_margin_pp=-3,cfo_margin_pp=-3,coverage_change_x=0))

    def result(self):
        return labels(self.x,self.at)

    def test_asymmetry(self):
        m=dict(state="WATCH",ticker="TEST",gics=40,relative_pe=.9,profitability="positive")
        self.assertEqual(baseline(m),"LONG_RESEARCH")
        self.assertEqual(baseline(dict(m,relative_pe=1.3)),"WATCH")

    def test_loss(self):
        self.assertEqual(baseline(dict(state="WATCH",ticker="TEST",profitability="negative",cash_flow_sign="negative")),"WATCH")
        self.assertTrue(self.result()["financial"])

    def test_finance(self):
        f=self.x["filing"]
        f.update(route="bank")
        self.assertIsNone(self.result()["financial"])
        f.update(roe_pp=-3,nim_pp=-1,capital_ratio_pp=0)
        self.assertTrue(self.result()["financial"])
        f.update(route="holding")
        self.assertIsNone(self.result()["financial"])

    def test_no_permission(self):
        r=self.result()
        self.assertTrue(r["conditional"])
        self.assertFalse(r["paper_fill_allowed"] or r["execution_allowed"])

    def test_market_fall(self):
        self.x["panel"]["index"][-1]["level"]=80
        self.assertFalse(self.result()["weak"])

    def test_regime(self):
        self.x["panel"]["index"][-1]["level"]=104
        self.assertTrue(self.result()["combined"])
        self.assertFalse(self.result()["conditional"])

    def test_late(self):
        self.x["filing"]["known"]="2027-01-01T00:00:00Z"
        self.assertIsNone(self.result()["financial"])
        self.x["panel"]["stock"][-1]["known"]="2027-01-01T00:00:00Z"
        self.assertIsNone(self.result()["weak"])

    def test_gap(self):
        self.x["panel"]["sector"].pop()
        self.assertIsNone(self.result()["combined"])

    def test_actions(self):
        self.x["panel"]["actions_reconciled"]=False
        self.assertIsNone(self.result()["weak"])
        self.assertAlmostEqual(scenario(30,13,7,2),2.3+91/365)

    def test_unknown(self):
        self.assertIsNone(labels({},self.at)["weak"])
        self.x["identity_verified"]=False
        self.assertIsNone(self.result()["financial"])
