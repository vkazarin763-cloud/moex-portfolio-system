import os
import sys
import time
import unittest
from unittest.mock import Mock
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from hashlib import sha256
import psycopg

sys.path[:0]=[str(Path(x).resolve()) for x in ("portfolio_calendar","pinned")]
from news_lease import Lease,reader,attest
from news_pages import Incomplete

S="a"*64
P="b"*64
W="c"*64


def connect():
    return psycopg.connect("host=127.0.0.1 user=portfolio_news_meter password=fixture dbname=postgres",autocommit=True)


def acquire(x):
    return x.acquire("NewsService.getNewsHistory",140,20,time.monotonic()+55)


def race(w):
    with connect() as db:
        return acquire(Lease(db,S,P,w))


class Coordinator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.getenv("DISPOSABLE_PORTFOLIO_CI")!="postgres17":
            raise RuntimeError("CI only")
        cls.admin=psycopg.connect("host=127.0.0.1 dbname=postgres user=postgres password=ci_only",autocommit=True)
        if cls.admin.info.server_version//10000!=17:
            raise RuntimeError("expected PG17")
        cls.admin.execute(Path("budget_postgres/news.sql").read_text())
        cls.admin.execute("create role portfolio_news_meter login password 'fixture' in role portfolio_news_client")

    def setUp(self):
        self.sql=self.admin.execute
        self.sql("truncate portfolio_budget.news_permits")
        self.sql("update portfolio_budget.news_control set enabled=true,latched=false,last_seen='-infinity'")
        self.db=self.enterContext(connect())
        self.x=Lease(self.db,S,P,W)
        self.now=self.sql("select clock_timestamp()").fetchone()[0]
        self.until=self.now+timedelta(seconds=60)
        self.sql("insert into portfolio_budget.news_permits(slot,evidence,observed,reset_at,quota,remaining) values (%s,%s,%s,%s,200,160)",(S,P,self.now,self.until))

    def test_race(self):
        with ProcessPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(race,[W,"d"*64])),1)

    def test_lost(self):
        self.assertTrue(acquire(self.x))
        self.assertTrue(self.x.reserve(1))
        self.assertFalse(race(W))
        self.assertFalse(self.x.reserve(1))
        self.sql("insert into portfolio_budget.news_permits(slot,evidence,observed,reset_at,quota,remaining) values (repeat('d',64),repeat('e',64),now(),now()+interval '60s',200,200)")
        self.assertFalse(acquire(Lease(self.db,"d"*64,"e"*64,"f"*64)))

    def test_expire(self):
        self.assertTrue(acquire(self.x))
        self.sql("update portfolio_budget.news_permits set observed=now()-interval '56s'")
        self.assertFalse(self.x.exclusive())

    def test_disabled(self):
        self.sql("update portfolio_budget.news_control set enabled=false")
        self.assertFalse(acquire(self.x))

    def test_rights(self):
        for role in ("anon","authenticated","service_role","portfolio_budget_client","portfolio_news_client"):
            self.sql("set role "+role)
            try:
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    self.sql("select * from portfolio_budget.news_permits")
                if role!="portfolio_news_client":
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                        self.sql("select portfolio_budget.news('acquire','a','b','c',140)")
                else:
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                        self.sql("select portfolio_budget.apply_charge('reserve','a','b','c','d','e',1,1,1)")
            finally:
                self.sql("reset role")

    def test_reader_and_latch(self):
        row=dict(name="NewsService.getNewsHistory",limit="200",remaining="160")
        fetch=Mock(return_value=(429,{}))
        with self.assertRaises(ValueError):
            reader(self.db,S,W,dict(quotas=[row]),self.now,time.monotonic(),fetch)
        fetch.assert_not_called()
        row["reset_time"]=self.until.isoformat()
        stamp=lambda t:t.isoformat(timespec="microseconds")
        proof=sha256(f"news/1|{S}|{stamp(self.now)}|200|160|{stamp(self.until)}".encode()).hexdigest()
        self.sql("update portfolio_budget.news_permits set evidence=%s",(proof,))
        pages=reader(self.db,S,W,dict(quotas=[row]),self.now,time.monotonic(),fetch)
        with self.assertRaises(Incomplete):
            pages.get_all_news_history(self.now-timedelta(days=1),self.now)
        fetch.assert_called_once()
        self.assertTrue(self.sql("select latched from portfolio_budget.news_control").fetchone()[0])

    def test_attestation(self):
        slot="e"*64
        row=dict(name="NewsService.getNewsHistory",limit="200",remaining="160",reset_time=self.until.isoformat())
        receipt=dict(quotas=[row])
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            attest(self.db,slot,receipt,self.now)
        self.sql("set role portfolio_news_attestor")
        try:
            attest(self.admin,slot,receipt,self.now)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                self.sql("update portfolio_budget.news_control set latched=false")
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                self.sql("select * from portfolio_budget.news_permits")
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                attest(self.admin,"d"*64,receipt,self.now-timedelta(seconds=5))
        finally:
            self.sql("reset role")
        altered=dict(quotas=[dict(row,remaining="200")])
        self.assertEqual(reader(self.db,slot,W,altered,self.now,time.monotonic(),Mock()).status,"blocked")
        self.assertEqual(reader(self.db,slot,W,receipt,self.now,time.monotonic(),Mock()).status,"collecting")

    def test_ceiling(self):
        self.assertTrue(acquire(self.x))
        self.sql("update portfolio_budget.news_permits set pages=139")
        self.assertTrue(self.x.reserve(140))
        self.assertFalse(self.x.reserve(141))

    def test_outage(self):
        self.db.close()
        self.assertFalse(acquire(self.x))


if __name__=="__main__":
    unittest.main()
