from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
import unittest
from unittest.mock import patch

from portfolio_engine.paper import experimental as engine, entry_evidence as e
from portfolio_engine.paper.book import initial
from portfolio_engine.tests.entry_fixture import bind
from portfolio_engine.tests.test_experimental_paper import NOW, gate, envelope, quotes, OPEN, WAIT


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.book = initial(Decimal("100000"))
        self.q = quotes()
        self.p = envelope(rows=[gate()])
        self.d = bind(self.book,self.p,self.q,OPEN,NOW)

    def packets(self):
        r=self.d.review
        return engine.packets(r.data,r.hypotheses,self.p,r.direction,self.book,
                              cutoff=r.cutoff,root=r.root,financial=r.financial)

    def cycle(self):
        return engine.cycle(self.book,self.p,self.q,OPEN,NOW,decision=self.d)

    def repin(self):
        # Simulate a genuine receipt over a semantically invalid packet.
        r=self.d.review
        g=self.p["rows"][0]
        h=r.hypotheses["rows"][0]
        src=r.data["rows"][0]
        src["analyst"]["subject"]=e.digest([e.VERSION,src["preliminary_metrics"],h])
        r.direction["rows"][0]["subject"]=e.digest([e.VERSION,src,h,g])
        root=e.snapshot(r.data,r.hypotheses,self.p,r.direction,self.book,r.cutoff)
        intent=e.digest([root,self.d.decided.isoformat(),OPEN])
        self.d=replace(self.d,review=replace(r,root=root),intent=intent,
                       observation=e.digest([intent,self.q]))

    def test_pipeline(self):
        before=deepcopy(self.book)
        rows=self.packets()
        self.assertEqual(rows[0]["entry_status"],"PAPER_ELIGIBLE")
        self.assertEqual(rows[0]["evidence_root"],self.d.review.root)
        with patch.object(engine,"select",return_value=dict(status="completed",selection=OPEN)):
            selected=engine.select_batches(rows,{})["selection"]
        book,decisions=engine.cycle(self.book,self.p,self.q,selected,NOW,decision=self.d)
        self.assertEqual(decisions[0]["status"],"indicative_open")
        self.assertFalse(book["fills"][0]["execution_allowed"])
        self.assertEqual(self.book,before)
        self.assertEqual(self.cycle()[0],book)
        self.book=book
        self.assertEqual(self.packets()[0]["entry_status"],"HELD_REVIEW")
        later=NOW+timedelta(seconds=10)
        result,_=engine.cycle(book,self.p,envelope(quotes={}),WAIT,later)
        self.assertEqual(result["fills"],book["fills"])
        self.assertIn("TEST",result["positions"])

    def test_archived_four_reasons_and_legacy_bypass(self):
        g=gate(blocked=["news_snapshot_not_clear","analyst_missing",
                        "independent_direction_review_pending","nonqualified_eligibility_pending"])
        p=envelope(rows=[g])
        rows=engine.packets(envelope(rows=[dict(issuer_key="issuer")]),
            envelope(rows=[dict(ticker="TEST",news_status="not_assessed")]),p,envelope(rows=[]),self.book)
        self.assertEqual(rows[0]["entry_status"],"WATCH")
        self.assertTrue(set(g["blocked"]) <= set(rows[0]["blockers"]))
        with patch.object(engine,"select") as call:
            self.assertEqual(engine.select_batches(rows,{})["selection"],WAIT)
            call.assert_not_called()
        self.assertFalse(engine.cycle(self.book,p,quotes(),OPEN,NOW)[0]["fills"])
        self.assertFalse(engine.cycle(self.book,self.p,self.q,OPEN,NOW)[0]["fills"])

    def test_individual_failures(self):
        late=(NOW-timedelta(seconds=1)).isoformat()
        old=(NOW-timedelta(days=300)).isoformat()
        for section,key,value in [
            ("g","blocked",["analyst_missing"]),("g","listing_pass",1),
            ("g","broker_direction_pass",False),("g","broker_identity_pass",None),
            ("g","hypothesis","other"),("g","paper_research_allowed",False),
            ("h","news_status","not_assessed"),("h","analyst_present",False),
            ("h","issuer_key","other"),("a","verdict","unknown"),("a","known_at",late),
            ("m","known_at",late),("m","source","bad"),("m","as_of",old),
            ("m","reasons",["reporting_period_unknown"]),
            ("r","status","cached"),("r","verdict","needs_evidence"),
            ("r","provider","groq"),("r","known_at",late),("r","hypothesis","SHORT_RESEARCH"),
            ("n","pending",[1]),("n","coverage","partial"),("n","end",old),
            ("n","start",late),("n","known_at",late),
            ("i","level",True),("i","eligibility","unknown"),("i","board","OTHER"),
            ("i","trading","closed"),("i","isin","RU0000000002"),("i","broker_at",old),
            ("i","listing_at",late),("i","lot",11),("i","permission","SHORT_RESEARCH")]:
            with self.subTest(section=section,key=key):
                self.setUp()
                r=self.d.review
                g=self.p["rows"][0]
                src=r.data["rows"][0]
                fields={"g":g,"h":r.hypotheses["rows"][0],"a":src["analyst"],
                        "r":r.direction["rows"][0],"i":g["instrument"],"n":g["news"],
                        "m":src["preliminary_metrics"]}
                fields[section][key]=value
                self.repin()
                self.assertFalse(self.packets()[0]["open_candidate"])
                self.assertFalse(self.cycle()[0]["fills"])

    def test_quotes(self):
        for k,v in (("ask_at",self.d.decided.isoformat()),("session","halted"),
                    ("bid_shares",9),("ask_shares",True),("symbol","OTHER"),
                    ("bid","NaN"),("ask","101"),("bid","102"),("received_at","bad")):
            with self.subTest(k=k):
                self.setUp()
                self.q["quotes"]["TEST"][k]=v
                self.repin()
                self.assertFalse(self.cycle()[0]["fills"])

    def test_short(self):
        for key,value in (("shares",0),("risk_rate","2.1121"),("margin_per_share_rub","101"),
                          ("expires",NOW.isoformat()),("apr","0.14"),("dividends","unknown"),
                          ("basis","unknown"),("known_at",None)):
            with self.subTest(key=key):
                self.p=envelope(rows=[gate(hypothesis="SHORT_RESEARCH",short_model_pass=True)])
                self.d=bind(self.book,self.p,self.q,OPEN,NOW)
                self.assertLess(self.cycle()[0]["positions"]["TEST"]["qty"],0)
                self.p["rows"][0]["loan"][key]=value
                self.repin()
                self.assertFalse(self.cycle()[0]["fills"])

    def test_duplicate_and_missing(self):
        r=self.d.review
        for doc in (r.data,r.direction,r.hypotheses,self.p):
            doc["rows"]*=2
            with self.assertRaises(ValueError):
                self.packets()
            doc["rows"].pop()
        del self.p["rows"][0]["news"]
        self.repin()
        self.assertFalse(self.cycle()[0]["fills"])

    def test_tamper(self):
        self.d.review.direction["rows"][0]["subject"]="0"*64
        self.assertFalse(self.packets()[0]["open_candidate"])
        self.assertFalse(self.cycle()[0]["fills"])
        self.setUp()
        self.q["quotes"]["TEST"]["bid"]="99.95"
        self.assertFalse(self.cycle()[0]["fills"])
        self.setUp()
        for key in ("observation","intent"):
            self.d=replace(self.d,**{key:"0"*64})
            self.assertFalse(self.cycle()[0]["fills"])
            self.setUp()

    def test_wrong_version_or_pin(self):
        for k in ("base","schema"):
            self.setUp()
            self.p[k]="unknown"
            self.assertFalse(self.packets()[0]["open_candidate"])
            self.assertFalse(self.cycle()[0]["fills"])

    def test_stale_decision_and_book_drift(self):
        later=NOW+timedelta(minutes=10)
        self.assertFalse(engine.cycle(self.book,self.p,self.q,OPEN,later,decision=self.d)[0]["fills"])
        self.book["turnover"]="1"
        self.assertFalse(self.cycle()[0]["fills"])
