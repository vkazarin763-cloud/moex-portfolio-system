"""Synthetic mechanics only. Never imported by the observation job."""
import unittest
from datetime import datetime, timezone, timedelta
from .financial_fixture import financial, receipt, digest
from decimal import Decimal as D
from portfolio_engine.paper.book import cycle, initial
from portfolio_engine.paper.market import checkpoint


class Paper(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 20, tzinfo=timezone.utc)
        stamp = self.now.isoformat()
        d = checkpoint()["identity"]
        issuer = next(g["issuer_key"] for g in d["issuer_groups"] if "SNGS" in g["tickers"])
        isin = next(i["isin"] for i in d["instruments"] if i["secid"] == "SNGS")
        self.market = dict(quotes={"SNGS":dict(at=stamp, open=True, level=1, isin=isin, lot=10,
            tick=.01, bid=100, ask=100, turnover=20000000)}, indices={"IMOEX":dict(at=stamp,price=100)})
        self.news = dict(complete=True, at=stamp, watch=[])
        primary = dict(issuer_key=issuer, accounting_basis="IFRS_GROUP_TTM", unit="RUB",
            reporting_currency="RUB", period_start="2025-10-01", period_end="2026-09-30",
            cfo=500, capex=100, fcf=400)
        self.row = dict(**primary, approved=True, sector="test", primary=primary.copy(), isin=isin,
            published=stamp, retrieved=stamp, sha256="a"*64, url="https://example.org",
            lot=10, broker_at=stamp, tradable=True, nonqualified_allowed=True, events_clear=True,
            events_at=stamp, revenue=4000, profit=200, net_debt=20, ebitda=300, shares=50,
            dividend_ps=0, roe=.2, previous_fcf=100, value_12m=140, share_basis_verified=True,
            valuation_verified=True, available_qty=40)
        f = financial("SNGS",issuer,isin,self.now)
        f.update(period="2025-10-01T00:00:00+00:00",as_of="2026-09-30T00:00:00+00:00",
                 published_at=stamp,known_at=stamp)
        self.row.update(sector="energy",financial=f,sha256=f["content_sha256"])
        self.inputs = dict(rows={"SNGS":self.row},costs=dict(broker_bps=5,exchange_bps=1,slip_bps=2))
        self.book = initial(D(100000))

    def proofs(self):
        return (receipt(self.row["financial"],self.now,digest(["scenario/1",self.row])),)

    def step(self, seconds=0, trade=True):
        return cycle(self.book,self.market,self.inputs,self.news,self.now+timedelta(seconds=seconds),trade,financial=self.proofs())[0]

    def test_partial_restart_exit_dividend(self):
        self.book = self.step()
        self.assertEqual(self.book["fills"][0]["cancelled_remainder"],60)
        with self.assertRaisesRegex(ValueError,"duplicate"):
            self.step(1)
        stamp = self.now.isoformat()
        self.inputs["dividends"] = [dict(id="abc", verified=True, ticker="SNGS", entitlement_at=stamp,
                                         paid_at=stamp, per_share=2)]
        self.row["value_12m"] = 100
        self.market["quotes"]["SNGS"]["at"] = (self.now+timedelta(seconds=2)).isoformat()
        self.book = self.step(2)
        self.assertEqual(self.book["positions"],{})
        self.assertEqual(self.step(3)["cash"], self.book["cash"])
        self.assertEqual(self.book["dividends"],{"abc":"80"})
        self.assertEqual(D(self.book["gross_realized"]),D("-1.6"))

    def test_short_requires_borrow(self):
        self.row.update(fcf=-100,cfo=0,value_12m=50)
        self.row["primary"].update(fcf=-100,cfo=0)
        self.row["financial"]["facts"].update(fcf=-100,cfo=0)
        self.assertFalse(self.step()["positions"])
        self.row.update(shortable=True,borrow_at=self.now.isoformat(),borrow_apr=".1",borrow_qty=20)
        self.book = self.step()
        self.assertEqual(self.book["positions"]["SNGS"]["qty"],-20)
        self.assertGreater(D(self.step(30,False)["borrow"]),0)

    def test_withhold(self):
        for k,v in (("published","2027-01-01T00:00:00Z"),("cfo",600),("nonqualified_allowed",False),
                    ("sector","bank"),("approved",False),("lot",1),("profit",None)):
            old = self.row[k]
            self.row[k] = v
            self.assertFalse(self.step()["fills"],k)
            self.row[k] = old
        self.assertFalse(self.step(121)["fills"])
        self.news["watch"] = ["SNGSP"]
        self.assertFalse(self.step()["fills"])

    def test_stale_holding(self):
        self.book = self.step()
        with self.assertRaisesRegex(ValueError,"unpriced"):
            self.step(121)

    def test_conflict(self):
        from unittest.mock import patch
        from portfolio_engine.paper.store import request
        with patch.dict("os.environ",SUPABASE_SERVICE_ROLE_KEY="fixture"), patch("requests.request") as http:
            http.return_value.status_code = 200
            http.return_value.json.return_value = []
            with self.assertRaises(RuntimeError):
                request("book",1,{"revision":2})
            self.assertEqual(http.call_count,1)
            with self.assertRaises(ValueError):
                request("verified",0,{})

    def test_ai_fallback(self):
        from unittest.mock import patch
        from portfolio_engine.paper.news import review
        ok = ([dict(impact="neutral", importance=2, horizon="short", evidence_id="0")],"model")
        with patch("portfolio_engine.paper.news.call",side_effect=[RuntimeError("429"),ok,ok]) as provider:
            disabled = set()
            self.assertEqual(review({},disabled)["provider"],"gigachat")
            review({},disabled)
            self.assertEqual([x.args[1] for x in provider.call_args_list],["groq","gigachat","gigachat"])
        with patch("portfolio_engine.paper.news.call",side_effect=ValueError("Provider moderation")) as provider:
            self.assertTrue(review({},set())["deferred"])
            self.assertEqual(provider.call_count,1)

    def test_no_verified_evidence(self):
        b,decisions = cycle(self.book,self.market,{},self.news,self.now,True)
        self.assertEqual(len(decisions),260)
        self.assertFalse(b["positions"])
        self.assertEqual(decisions["VEON-RX"]["reason"],"issuer_unresolved")
        self.assertEqual(sum(d["reason"] == "missing_verified_report" for d in decisions.values()),259)

    def test_bad_quote_fails_closed_without_parsing_other_instruments(self):
        from portfolio_engine.paper.market import eligible, fresh, timestamp
        valid=self.market["quotes"]["SNGS"]
        self.assertTrue(eligible(valid,self.now))
        for value in (None,"bad","2026-12-20T00:00:00",123):
            self.assertFalse(fresh(value,self.now))
            self.assertFalse(eligible(dict(valid,at=value),self.now))
        self.assertFalse(eligible(dict(valid,open="false"),self.now))
        self.assertFalse(eligible(dict(valid,level=True),self.now))
        self.assertFalse(eligible({"open":True},self.now))
        self.assertIsNone(timestamp({"SYSTIME":"bad","UPDATETIME":"12:00:00"}))
        self.assertIsNone(timestamp({"SYSTIME":"2026-12-20 12:00:00","UPDATETIME":"bad"}))
        self.assertIsNotNone(timestamp({"SYSTIME":"2026-12-20 12:00:00","UPDATETIME":"11:59:59"}))

    def test_cas_replay_and_cash_tampering(self):
        self.book = self.step()
        with self.assertRaisesRegex(ValueError,"out_of_order"):
            self.step()
        self.book["cash"] = "1"
        with self.assertRaisesRegex(ValueError,"reconciliation"):
            self.step(1,False)

    def test_account_reconciliation(self):
        from portfolio_engine.paper.broker import reconcile
        from portfolio_engine.execution.finam_readonly import BrokerAccountSnapshot, BrokerPosition
        pos = BrokerPosition("SBER@MISX",D(10),None,None)
        snapshot = BrokerAccountSnapshot("fixture","test","active",None,None,(("RUB",D("10")),),(pos,))
        self.assertEqual(reconcile(snapshot,{"SBER":{"qty":10}},"10"),
                         {"cash_mismatch":False,"position_mismatches":[]})
        self.assertTrue(reconcile(snapshot,{},"11")["cash_mismatch"])
        self.assertEqual(reconcile(snapshot,{},"11")["position_mismatches"],["SBER@MISX"])

    def test_daily_history_and_indices(self):
        self.book = self.step()
        self.market["indices"]["IMOEX"]["price"] = 101
        b = self.step(30,False)
        self.assertEqual(len(b["history"]),1)
        self.assertNotIn("index_return",b["benchmarks"]["IMOEX"])
        self.assertEqual(b["benchmarks"]["MCFTR"]["status"],"comparison_blocked")
        self.assertFalse(b["risk"]["gross_breach"])
