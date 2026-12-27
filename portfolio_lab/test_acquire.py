from datetime import timedelta
import sqlite3
import unittest
from unittest.mock import Mock, patch

import requests

from .acquire import Public, setup, news_window, utc, market
from .cycle import batch


class Acquisition(unittest.TestCase):
    def test_complete_empty_and_revision(self):
        end = utc()
        start = end-timedelta(hours=1)
        reader = Mock()
        reader.get_news_history.return_value = {"items":[]}
        self.assertTrue(news_window(reader,start,end)["complete"])
        item = dict(source="fixture",id=42,version=1,published_at=start.isoformat())
        reader.get_news_history.side_effect = [
            dict(items=[item],next_cursor="next"),
            dict(items=[dict(item,version=2,deleted=True)])]
        r = news_window(reader,start,end)
        self.assertTrue(r["complete"])
        self.assertEqual(len(r["events"]),1)
        self.assertTrue(r["events"][0]["withdrawn"])

    def test_partial_window(self):
        end = utc()
        reader = Mock()
        reader.get_news_history.return_value = dict(items=[],next_cursor="loop")
        self.assertFalse(news_window(reader,end-timedelta(hours=1),end)["complete"])
        reader.get_news_history.side_effect = RuntimeError("outage")
        self.assertFalse(news_window(reader,end-timedelta(hours=1),end)["complete"])

    def test_cache_and_denial(self):
        with sqlite3.connect(":memory:") as db, patch("requests.Session.get") as get:
            setup(db)
            client = Public(db)
            url = "https://ir.yandex.ru/test"
            r = get.return_value.__enter__.return_value
            r.status_code = 200
            r.headers = {}
            r.iter_content.return_value = [b"one"]
            self.assertEqual(client.get(url,60).content,b"one")
            self.assertEqual(client.get(url,60).content,b"one")
            self.assertEqual(client.calls,1)
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            self.assertTrue(get.call_args.kwargs["verify"])
            r.iter_content.return_value = [b"two"]
            client.get(url)
            self.assertEqual(db.execute("select count(*) from blobs").fetchone()[0],2)
            r.status_code = 403
            client.get(url)
            with self.assertRaises(ValueError):
                client.get(url+"2")

    def test_closed_and_failed(self):
        client = Mock()
        client._get.side_effect = ValueError("unavailable")
        from .sessions import MSK
        day = utc().astimezone(MSK).date().isoformat()
        r = market(client,["AAA"],dict(source="test",days={day:None}),{})
        self.assertEqual(r["session"],"closed")
        self.assertEqual(r["quotes_provider"],"unavailable_or_invalid")
        self.assertEqual(r["quotes"],{})

    def test_no_assumed_depth(self):
        client = Mock()
        def table(keys,row):
            return dict(columns=keys.split(),data=[row])
        client._get.return_value = dict(
            securities=table("SECID BOARDID ISIN LOTSIZE MINSTEP CURRENCYID",
                             ["AAA","TQBR","ISIN",10,0.01,"SUR"]),
            marketdata=table("SECID BOARDID BID OFFER SYSTIME UPDATETIME TRADINGSTATUS",
                             ["AAA","TQBR",10,10.01,"2025-01-10 11:00:00","10:59:59","T"]))
        q = batch(client,["AAA"],identity={"AAA":"ISIN"})
        self.assertIsNone(q["AAA"]["depth_lots"])
        self.assertEqual(batch(client,["AAA"],identity={"AAA":"OTHER"}),{})
        client._get.return_value["securities"]["data"][0][1] = "WRONG"
        self.assertEqual(batch(client,["AAA"],identity={"AAA":"ISIN"}),{})

    def test_reference_never_promoted(self):
        from .acquire import finam_reference
        now = utc()
        row = dict(symbol="AAA@MISX",exchange="MISX",currency="RUB",isin="ID",
                   lot_size=10,tick_size=0.01,last=50,as_of=now.isoformat())
        identity = {"AAA":"ID"}
        self.assertFalse(finam_reference([row],identity,now)["AAA"]["execution_ready"])
        self.assertTrue(finam_reference([row],identity,now+timedelta(days=1))["AAA"]["stale"])
        with self.assertRaises(ValueError):
            finam_reference([row],identity,now-timedelta(seconds=1))
        with self.assertRaises(ValueError):
            finam_reference([row],{"AAA":"OTHER"},now)

    def test_conflicting_revision(self):
        end = utc()
        reader = Mock()
        item = dict(source="fixture",id=42,version=1,published_at=end.isoformat())
        reader.get_news_history.return_value = dict(items=[item,dict(item,deleted=True)])
        self.assertFalse(news_window(reader,end-timedelta(hours=1),end)["complete"])
