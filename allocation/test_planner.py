from dataclasses import replace
from datetime import timedelta
import unittest
from .__main__ import sample, fixture, NOW, stamp
from .planner import Policy, current, plan, reconcile, evidence


class Allocation(unittest.TestCase):
    def test_flows(self):
        for stage,n in zip(("start","plus","more","withdraw"),(19,24,29,19)):
            a=sample(stage)
            self.assertEqual(reconcile(a,NOW)["pnl"],0)
            d=plan(fixture(a),NOW)
            self.assertEqual(d.shares,n)
            self.assertEqual(d.commission,n+1)
            self.assertIn("НЕ ОТПРАВЛЕНА",d.text())

    def test_no_churn(self):
        for stage in ("tiny","watch","partial","cancelled"):
            self.assertIsNone(plan(fixture(sample(stage)),NOW))

    def test_pending(self):
        a=sample("partial")
        b=reconcile(a,NOW)
        self.assertEqual((b["free"],b["pnl"],b["gross"]["TEST"]),(899990,-44,99960))
        a["actual"]["TEST"]=10
        self.assertRaises(ValueError,reconcile,a,NOW)

    def test_exit(self):
        a=sample("exit")
        d=plan(fixture(a),NOW)
        self.assertEqual((d.side,d.shares,d.commission),("SELL",4,116))
        a["fills"][0]["settled"]=False
        a["sellable"]["TEST"]=0
        self.assertIsNone(plan(fixture(a),NOW))

    def test_unsettled_sale(self):
        a=sample("exit")
        a["orders"].append(dict(a["orders"][0],id="s",side="SELL",shares=4,limit=9990,
                                status="filled",at=stamp(200)))
        a["fills"].append(dict(a["fills"][0],id="sf",order="s",at=stamp(100),
                               fee=116,price=9990,settled=False))
        a.update(actual=dict(TEST=0),projected=dict(TEST=0),sellable=dict(TEST=0),
                 available=959880,cash=959880,nav=999840)
        self.assertEqual(reconcile(a,NOW)["free"],959880)
        a["available"]+=39960
        self.assertIsNone(plan(fixture(a),NOW))

    def test_conflicting_history(self):
        a=sample("exit")
        a["fills"]*=2
        self.assertIsNone(plan(fixture(a),NOW))
        a=sample("exit")
        a["orders"][0]["filled"]=5
        self.assertIsNone(plan(fixture(a),NOW))

    def test_bad_account(self):
        for key,value in dict(currency="USD",cash_basis="buying_power",margin=True,complete=False,
                              cash=None,available=999999,session="closed",at=stamp(-1),
                              session_end=stamp(1),nav=1,exchange=None,BUY=False).items():
            a=sample()
            a[key]=value
            self.assertIsNone(plan(fixture(a),NOW),key)
        a=sample()
        del a["available"]
        self.assertIsNone(plan(fixture(a),NOW))

    def test_unsettled_deposit(self):
        a=sample("more")
        a["flows"][-1]["settled"]=False
        self.assertIsNone(plan(fixture(a),NOW))

    def test_lots(self):
        for lot in (0,20,10):
            a=sample()
            a["instruments"]["TEST"]["lot"]=lot
            d=plan(fixture(a),NOW)
            self.assertEqual(d and (d.shares,d.lots),(10,1) if lot==10 else None)
        a=sample()
        a["instruments"]["TEST"]["tick"]=3
        self.assertIsNone(plan(fixture(a),NOW))

    def test_positive_gate(self):
        s=fixture(sample())
        s[3].review.data["rows"][0]["financial"].clear()
        self.assertIsNone(plan(s,NOW))
        a,p,q,d,c=fixture(sample())
        self.assertIsNone(plan((a,p,q,replace(d,review=replace(d.review,financial=())),c),NOW))

    def test_quote(self):
        for k,v in dict(ask_shares=0,bid_at=stamp(400),ask_at=stamp(-1),bid="100",session="halt").items():
            a,p,q,d,c=fixture(sample())
            q["quotes"]["TEST"][k]=v
            d=replace(d,observation=evidence.digest([d.intent,q]))
            self.assertIsNone(plan((a,p,q,d,c),NOW))

    def test_cost_and_reserve(self):
        a=sample()
        a["scenario"]["exit_bid"]=11501
        self.assertIsNone(plan(fixture(a),NOW))
        self.assertIsNone(plan(fixture(sample()),NOW,Policy(reserve=9999)))
        self.assertIsNone(plan(fixture(sample()),NOW,Policy(turnover=10)))

    def test_concentration(self):
        a=sample()
        a["instruments"]["OTHER"]=dict(a["instruments"]["TEST"],isin="RU0000000002")
        a["orders"]=[dict(id="buy",account=a["account"],at=stamp(10),ticker="OTHER",
                          side="BUY",shares=15,filled=0,limit=10000,status="active")]
        a["actual"]["OTHER"]=a["sellable"]["OTHER"]=0
        a["projected"]["OTHER"]=15
        a["available"]=849985
        self.assertEqual(plan(fixture(a),NOW).shares,4)
        a["instruments"]["OTHER"]["issuer"]="other"
        self.assertEqual(plan(fixture(a),NOW,Policy(sector=2000)).shares,4)

    def test_replace_and_expire(self):
        s=fixture(sample())
        d=plan(s,NOW)
        self.assertTrue(current(d,fixture(sample()),NOW))
        self.assertFalse(current(d,fixture(sample("plus")),NOW))
        self.assertFalse(current(d,s,NOW+timedelta(seconds=25)))
        self.assertFalse(current(replace(d,shares=1000),s,NOW))
        s[0]["review"]="thesis_invalidated"
        self.assertFalse(current(d,s,NOW))

    def test_single_revision(self):
        from .planner import select
        s=fixture(sample())
        self.assertIsNone(select([],NOW))
        self.assertEqual(select([s,s],NOW),plan(s,NOW))
        self.assertIsNone(select([s,fixture(sample("plus"))],NOW))

    def test_deposit_does_not_trigger(self):
        a=sample("cancelled")
        a["flows"].append(dict(a["flows"][0],id="new",at=stamp(7),amount=250000))
        for key in ("nav","cash","available"):
            a[key]+=250000
        self.assertEqual(reconcile(a,NOW)["pnl"],-44)
        self.assertIsNone(plan(fixture(a),NOW))
