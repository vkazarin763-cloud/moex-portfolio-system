"""Disposable CI cluster only. No network providers or Supabase endpoints."""
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
import os
import unittest
from unittest.mock import patch, Mock
import psycopg
from portfolio_engine.fundamentals import postgres_budget as pg, issuer_analyst_research as ai
from portfolio_engine.fundamentals.synthesis_budget import digest

def race(ticket):
    return pg.execute(ticket,"reserve",20000)


def validator(result,batch):
    if result!={"ok":True}:
        raise ValueError()
    return result


class Shared(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.getenv("DISPOSABLE_PORTFOLIO_CI")!="postgres17":
            raise unittest.SkipTest("requires ephemeral CI service")
        cls.db=psycopg.connect("host=127.0.0.1 dbname=postgres user=postgres password=ci_only",autocommit=True)
        if cls.db.info.server_version//10000!=17:
            raise RuntimeError("expected PostgreSQL 17")
        cls.db.execute("CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS")
        cls.db.execute(Path("budget_postgres/install.sql").read_text())
        cls.db.execute("CREATE ROLE portfolio_meter LOGIN PASSWORD 'fixture' IN ROLE portfolio_budget_client")

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self.db.execute("TRUNCATE portfolio_budget.slots,portfolio_budget.policy,portfolio_budget.attempts")
        t=self.db.execute("SELECT floor(extract(epoch from clock_timestamp()))::bigint").fetchone()[0]
        self.now=t
        self.c=pg.Charge("a"*64,digest(["groq","test","b"*64,"free_only"]),
            digest("20270104-1130"),digest("cycle"),digest("request"),t-1,t+240)
        self.db.execute("INSERT INTO portfolio_budget.policy VALUES(true,%s,%s,%s,%s,60,150000,60,150000,0,false)",
                        (self.c.policy,self.c.route,t-30,t+3600))
        self.db.execute("INSERT INTO portfolio_budget.slots(id,starts) VALUES(%s,%s)",(self.c.slot,t-10))
        self.enterContext(patch.dict(os.environ,dict(PORTFOLIO_BUDGET_BACKEND="postgres",
            PORTFOLIO_PG_HOST="127.0.0.1",PORTFOLIO_PG_PASSWORD="fixture",
            PORTFOLIO_EVIDENCE_AT=str(t-1),PORTFOLIO_EVIDENCE_UNTIL=str(t+240),
            PORTFOLIO_SLOT="20270104-1130",PORTFOLIO_CYCLE="cycle",PORTFOLIO_ORG_SHA256="b"*64,
            PORTFOLIO_EVIDENCE_SHA256="d"*64,PORTFOLIO_POLICY_SHA256="a"*64,GROQ_MODEL="test",
            GROQ_API_KEY="mock",PORTFOLIO_USAGE_FILE="")))
        self.post=self.enterContext(patch.object(ai.requests,"post"))
        self.post.return_value=Mock(status_code=200,headers={})
        self.post.return_value.json.return_value=dict(model="test",choices=[dict(
            finish_reason="stop",message=dict(content='{"ok":true}'))],
            usage=dict(prompt_tokens=90,completion_tokens=10,total_tokens=100))

    def call(self,i=1):
        return ai.call([{"sample":i}],"groq",system="mock",validator=validator)

    def test_transport(self):
        self.call()
        with self.assertRaises(ai.ProviderFailure):
            self.call()
        self.assertEqual(self.post.call_count,1)
        self.assertEqual(self.db.execute("SELECT charged,outcome FROM portfolio_budget.attempts").fetchone(),(100,"ok"))

    def test_lost(self):
        self.post.side_effect=TimeoutError()
        with self.assertRaises(TimeoutError):
            self.call()
        with self.assertRaises(ai.ProviderFailure):
            self.call()
        self.assertEqual(self.db.execute("SELECT reserved=charged AND outcome IS NULL FROM portfolio_budget.attempts").fetchone(),(True,))
        self.assertEqual(self.post.call_count,1)

    def test_rate(self):
        self.post.return_value.status_code=429
        self.post.return_value.json.return_value={"error":{"message":"TPM"}}
        with self.assertRaises(ai.ProviderRateLimit):
            self.call()
        with self.assertRaises(ai.ProviderFailure):
            self.call(2)
        self.assertEqual(self.post.call_count,1)
        self.assertEqual(self.db.execute("SELECT outcome,charged=reserved FROM portfolio_budget.attempts").fetchone(),("429",True))

    def test_storage(self):
        os.environ["PORTFOLIO_PG_PASSWORD"]="wrong"
        with self.assertRaises(ai.ProviderFailure):
            self.call()
        self.post.assert_not_called()

    def test_race(self):
        import multiprocessing
        with ProcessPoolExecutor(2,mp_context=multiprocessing.get_context("spawn")) as pool:
            self.assertEqual(sum(pool.map(race,[self.c,replace(self.c,request=digest("other"))])),1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM portfolio_budget.attempts").fetchone(),(1,))

    def test_slot_ceiling(self):
        for i in range(15):
            self.assertTrue(pg.execute(replace(self.c,request=digest(i)),"reserve",2500))
        self.assertFalse(pg.execute(self.c,"reserve",1))

    def test_clock_and_policy(self):
        for ticket in (replace(self.c,known=self.now+60),replace(self.c,expiry=self.now-1),
                       replace(self.c,route=digest("other")),replace(self.c,policy=digest("unknown"))):
            self.assertFalse(pg.execute(ticket,"reserve",1))
        self.assertTrue(pg.execute(self.c,"reserve",1))
        self.assertFalse(pg.execute(replace(self.c,cycle=digest("second"),request=digest("r2")),"reserve",1))

    def test_rolling(self):
        # Simulate imported usage predating current policy.
        self.db.execute("INSERT INTO portfolio_budget.attempts VALUES(%s,%s,%s,0,149999,149999,'ok')",
                        (digest("prior"),self.c.slot,self.now-86000))
        self.assertFalse(pg.execute(self.c,"reserve",2))
        self.assertTrue(pg.execute(self.c,"reserve",1))
        self.db.execute("UPDATE portfolio_budget.attempts SET stamp=%s WHERE charged=149999",(self.now-86500,))
        self.assertTrue(pg.execute(replace(self.c,request=digest("later")),"reserve",2))

    def test_rights(self):
        for role in ("anon","authenticated","service_role","portfolio_meter"):
            self.db.execute("SET ROLE "+role)
            try:
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    self.db.execute("SELECT * FROM portfolio_budget.attempts")
                if role!="portfolio_meter":
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                        self.db.execute("SELECT portfolio_budget.apply_charge('x','','','','','',1,1,1)")
            finally:
                self.db.execute("RESET ROLE")

    def test_daily_two_slots(self):
        # Imported charges from another slot, counted in the Moscow day.
        other=digest("earlier")
        self.db.execute("INSERT INTO portfolio_budget.slots(id,starts) VALUES (%s,%s)",
                        (other,self.now-18000))
        self.db.execute("INSERT INTO portfolio_budget.attempts VALUES (%s,%s,%s,0,74999,74999,'ok')",
                        (digest("earlier-request"),other,self.now))
        self.assertFalse(pg.execute(self.c,"reserve",2))
        self.assertTrue(pg.execute(self.c,"reserve",1))
        self.assertFalse(pg.execute(replace(self.c,request=digest("more")),"reserve",1))

    def test_minute_and_settle_once(self):
        self.db.execute("UPDATE portfolio_budget.policy SET tpm=2000")
        self.assertTrue(pg.execute(self.c,"reserve",2000))
        second=replace(self.c,request=digest("second"))
        self.assertFalse(pg.execute(second,"reserve",1))
        self.assertTrue(pg.execute(self.c,"ok",1500))
        self.assertFalse(pg.execute(self.c,"ok",1))
        self.assertFalse(pg.execute(second,"reserve",501))
        self.assertTrue(pg.execute(second,"reserve",500))

    def test_overrun(self):
        self.assertTrue(pg.execute(self.c,"reserve",100))
        self.assertFalse(pg.execute(self.c,"ok",101))
        self.assertEqual(self.db.execute("SELECT outcome,charged FROM portfolio_budget.attempts").fetchone(),
                         ("overrun",101))
        self.assertFalse(pg.execute(replace(self.c,request=digest("new")),"reserve",1))

    def test_no_local_fallback(self):
        for mode in ("","local","typo"):
            with patch.dict(os.environ,{"GITHUB_ACTIONS":"true","PORTFOLIO_BUDGET_BACKEND":mode}):
                with self.assertRaises(ai.ProviderFailure):
                    self.call()
        self.post.assert_not_called()

    def test_lost_reservation_receipt(self):
        actual=pg.execute
        def lost(*args):
            self.assertTrue(actual(*args))
            raise TimeoutError()
        with patch.object(pg,"execute",side_effect=lost):
            with self.assertRaises(ai.ProviderFailure):
                self.call()
        with self.assertRaises(ai.ProviderFailure):
            self.call()
        self.post.assert_not_called()
