import json
import os
import unittest
from datetime import timedelta
from unittest.mock import patch,Mock

import ssl
from urllib.parse import parse_qs

from . import finam_source as f
from .acquire import news_window


class Pilot(unittest.TestCase):
    def setUp(self):
        self.t = f.now().replace(microsecond=0)
        self.start = self.t-timedelta(minutes=10)
        self.stop = self.t+timedelta(minutes=10)
        self.calendar = dict(source="test",days={self.t.astimezone(f.MSK).date().isoformat():
                                                [self.start.isoformat(),self.stop.isoformat()]})
        self.ids = {k:"test-"+k for k in f.PILOT}
        self.usage = dict(quotas=[dict(name=service+"."+k,limit="200",remaining=str(v+1),reset_time=self.stop.isoformat())
                                  for k,v in f.NEED.items() for service in [dict(GetNewsHistory="NewsService",LastQuote="MarketDataService").get(k,"AssetsService")]])
        self.pages = [dict(items=[]),dict(items=[])]
        self.status = 200
        self.conn = self.enterContext(patch.object(f,"HTTPSConnection"))
        self.request = self.conn.return_value.request
        self.request.side_effect = self.transport
        self.enterContext(patch.dict(os.environ,FINAM_API_SECRET="test-only"))
        self.enterContext(patch.object(f,"now",return_value=self.t))

    def transport(self,method,url,**kw):
        args,params = self.conn.call_args
        self.assertEqual(args,("api.finam.ru",))
        self.assertTrue(params["context"].check_hostname)
        self.assertEqual(params["context"].verify_mode,ssl.CERT_REQUIRED)
        self.assertTrue(url.startswith("/v1/"))
        path,_,query = url[4:].partition("?")
        self.assertEqual(method,"POST" if path=="sessions" else "GET")
        t = (self.t-timedelta(seconds=1)).isoformat()
        if path=="sessions":
            data = dict(token="private-test-token")
        elif path=="usage":
            data = self.usage
        elif path=="news/history":
            self.assertEqual(parse_qs(query)["filter.symbols"],["SBER@MISX","GAZP@MISX"])
            data = self.pages.pop(0)
        elif path=="assets/clock":
            data = dict(timestamp=self.t.isoformat())
        else:
            symbol = path.split("/")[1]
            k = symbol.split("@")[0]
            if path.endswith("/schedule"):
                data = dict(symbol=symbol,sessions=[dict(type="fixture",interval=dict(
                    start_time=self.start.isoformat(),end_time=self.stop.isoformat()))])
            elif path.endswith("/quotes/latest"):
                data = dict(symbol=symbol,quote=dict(symbol=symbol,timestamp=t,bid_time=t,ask_time=t,
                    bid=dict(value="10"),ask=dict(value="10.01"),bid_size=dict(value="20"),ask_size=dict(value="30")))
            else:
                data = dict(isin=self.ids[k],ticker=k,mic="MISX",board="TQBR",lot_size=dict(value="10"),
                            quote_currency="RUB")
        r = Mock(status=self.status)
        r.read1.side_effect = [json.dumps(data).encode(),b""]
        result = Mock()
        result.__enter__ = Mock(return_value=r)
        result.__exit__ = Mock(return_value=False)
        self.conn.return_value.getresponse.return_value = result
        return result

    def observe(self,prior=None,quotes=None):
        return f.observe(self.calendar,self.ids,dict(quotes=quotes or {}),prior or {},news_window)

    def test_two_sources_and_duplicate(self):
        p = self.observe()
        self.assertEqual(p["status"],"diagnostic_only")
        self.assertEqual(len(p["quotes"]),2)
        self.assertFalse(p["eligible"])
        self.assertEqual(p["calls"],11)
        self.assertNotIn("private-test",json.dumps(p))
        self.assertIsNone(p["quotes"]["SBER"]["depth_lots"])
        self.pages = [dict(items=[])]*4
        self.assertEqual(self.observe(p)["status"],"duplicate")
        other = dict(p["quotes"]["SBER"],ask=1010)
        self.assertEqual(self.observe(quotes={"SBER":other})["status"],"source_disagreement")

    def test_overlap_withdrawal(self):
        t = self.t-timedelta(hours=3,seconds=1)
        event = dict(source="fixture",id="1",version="1",published_at=t.isoformat(),
                     received_at=(t+timedelta(minutes=2)).isoformat())
        self.pages = [dict(items=[dict(event,version="2",deleted=True)]),dict(items=[event])]
        news = self.observe()["news"]
        self.assertTrue(news["complete"])
        self.assertTrue(news["events"][0]["withdrawn"])
        self.assertEqual(len(news["events"]),1)

    def test_page_cap(self):
        self.pages = [dict(items=[],next_cursor=str(i)) for i in range(4)]
        p = self.observe()
        self.assertEqual(p["status"],"news_incomplete")
        self.assertEqual(p["calls"],8)
        self.assertFalse(p["quotes"])

    def test_no_quota(self):
        self.usage["quotas"].pop()
        self.assertEqual(self.observe()["status"],"quota")
        self.assertEqual(self.request.call_count,2)

    def test_closed(self):
        self.calendar["days"] = dict.fromkeys(self.calendar["days"])
        self.assertEqual(self.observe()["status"],"closed_or_outside_window")
        self.request.assert_not_called()

    def test_network(self):
        self.request.side_effect = TimeoutError("private-test")
        self.assertEqual(self.observe()["status"],"network")
        self.request.assert_called_once()

    def test_no_retry_no_redirect(self):
        for status in (302,429):
            self.status = status
            self.assertEqual(self.observe()["calls"],1)
        with self.assertRaises(f.Blocked):
            f.Reader()._request("https://example.invalid")
        with self.assertRaises(f.Blocked):
            f.Reader()._request("LastQuote","OTHER")
        self.assertEqual(self.request.call_count,2)

    def test_exclusive_publication_boundary(self):
        self.pages = [dict(items=[dict(id="2",source="fixture",version="1",published_at=self.t.isoformat())])]
        self.assertEqual(self.observe()["status"],"news_incomplete")

    def test_stale_side_and_size(self):
        original = self.transport
        for field,value,expected in (("ask_time",self.start.isoformat(),"stale_or_future"),
                                     ("bid_size",dict(value="0"),"decimal")):
            def altered(method,url,**kw):
                result = original(method,url,**kw)
                if url.endswith("quotes/latest"):
                    r = result.__enter__.return_value
                    data = json.loads(next(r.read1.side_effect))
                    data["quote"][field] = value
                    r.read1.side_effect = [json.dumps(data).encode(),b""]
                return result
            self.request.side_effect = altered
            self.pages = [dict(items=[])]*2
            self.assertEqual(self.observe()["status"],expected)

    def test_budget_bytes_and_deadline(self):
        r = f.Reader()
        r.deadline = 0
        with self.assertRaises(f.Blocked):
            r.connect()
        self.request.assert_not_called()
        r = f.Reader()
        r.bytes = 4_000_000
        with self.assertRaises(f.Blocked):
            r.connect()
        self.request.assert_called_once()

    def test_no_quotes_if_schedule_fails(self):
        def no_session(method,url,**kwargs):
            result = self.transport(method,url,**kwargs)
            if url.endswith("/schedule"):
                result.__enter__.return_value.read1.side_effect = [b'{"symbol":"SBER@MISX","sessions":[]}',b'']
            return result
        self.request.side_effect = no_session
        self.assertEqual(self.observe()["status"],"schedule")
        self.assertEqual(self.request.call_count,3)

    def test_no_unauthorized_route(self):
        reader = f.Reader()
        for name in ["accounts","orders","usage/../accounts","https://api.finam.ru","session?x"]:
            with self.assertRaises(f.Blocked):
                reader._request(name)
        self.conn.assert_not_called()

    def test_probe_unverified_weekend(self):
        from . import finam_probe
        self.t = f.parse_time("2026-12-27T10:05:00+03:00")
        with patch.object(f,"now",return_value=self.t):
            self.assertEqual(finam_probe.probe(),dict(status="calendar_unverified",calls=0))
        self.conn.assert_not_called()

    def test_probe_redaction(self):
        from . import finam_probe
        from contextlib import redirect_stdout,redirect_stderr
        import io
        self.ids = finam_probe.IDENTITY
        self.t = f.parse_time("2026-12-28T10:40:00+03:00")
        self.start,self.stop = self.t-timedelta(minutes=5),self.t+timedelta(minutes=5)
        for q in self.usage["quotas"]:
            q["reset_time"] = self.stop.isoformat()
        self.pages[0]["items"] = [dict(source="private-source",id="7",version="1",title="private-title",
                                       published_at=self.start.isoformat())]
        for failure,status in [(None,"diagnostic_only"),(TimeoutError("private-token"),"network"),
                               (ValueError("private-token"),"schema"),(Exception("private-token"),"internal_error")]:
            if failure:
                self.request.side_effect = failure
            stream = io.StringIO()
            with patch.object(f,"now",return_value=self.t),patch.dict(os.environ,FINAM_API_SECRET="private-test"), \
                    redirect_stdout(stream),redirect_stderr(stream):
                finam_probe.main()
            self.assertNotIn("private",stream.getvalue())
            self.assertNotIn("RU000",stream.getvalue())
            output = json.loads(stream.getvalue())
            self.assertEqual(output["status"],status)
            if not failure:
                self.assertEqual(output["news_count"],1)
                self.assertEqual(output["identities_and_quotes_checked"],2)
                self.assertEqual(output["calls"],11)

    def historical(self):
        self.usage = dict(quotas=[dict(name=name,limit="200",remaining="200") for name in (
            "NewsService.getNewsHistory","AssetsService.clock","AssetsService.getAsset",
            "AssetsService.schedule","MarketDataService.lastQuote")])

    def test_historical(self):
        self.historical()
        self.pages = [dict(items=[],next_cursor="a"),dict(items=[])]*2
        p = self.observe()
        self.assertEqual((p["status"],p["calls"]),("diagnostic_only",13))
        self.assertEqual(p["quota_missing_reset"],5)
        self.assertFalse(p["eligible"])

    def test_rejected_rows_stop_at_usage(self):
        for key,value,reason in [
            ("name","Unknown.clock","missing_method"),("name","AssetsService.CLOCK","missing_method"),
            ("name","x.AssetsService.Clock","missing_method"),("remaining","1","insufficient"),
            ("remaining","201","malformed"),("limit","-1","malformed"),
            ("remaining","NaN","malformed"),("remaining","Infinity","malformed"),
            ("remaining",True,"malformed"),("remaining","-2","malformed"),
            ("remaining",None,"malformed"),("reset_time",None,"invalid_reset"),
            ("reset_time","2026-13-01T00:00:00Z","invalid_reset"),
            ("reset_time","2026-12-28T10:00:00","invalid_reset"),
            ("reset_time",self.t.isoformat(),"expired_reset")]:
            with self.subTest(key=key,value=value):
                self.historical()
                self.usage["quotas"][1][key]=value
                p=self.observe()
                self.assertEqual((p["status"],p["calls"],p["quota_reason"]),("quota",2,reason))
                self.assertFalse(p["quota_ok"])

    def test_alias_collision(self):
        for name in ("AssetsService.clock","AssetsService.Clock"):
            self.historical()
            self.usage["quotas"].append(dict(name=name,remaining="50",limit="100"))
            p=self.observe()
            self.assertEqual((p["quota_reason"],p["calls"]),("duplicate",2))

    def test_local_deadline(self):
        self.historical()
        with patch.object(f.time,"monotonic",return_value=100) as clock:
            r=f.Reader()
            r.connect()
            clock.return_value+=f.LOCAL_SECONDS
            with self.assertRaises(f.Blocked):
                r._request("Clock")
            self.assertEqual((r.calls,r.quota_reason),(2,"local_timeout"))

    def test_method_budget_and_429_latch(self):
        for status,reason in ((200,"method_budget"),(429,"rate_limit")):
            self.status=200
            r=f.Reader()
            r.connect()
            self.status=status
            with self.assertRaises(f.Blocked):
                r._request("Clock")
                r._request("Clock")
            with self.assertRaisesRegex(f.Blocked,"stopped"):
                r._request("Schedule","SBER")
            self.assertEqual((r.calls,r.quota_reason),(3,reason))

    def test_reset_expires_during_cycle(self):
        r=f.Reader()
        r.connect()
        with patch.object(f,"now",return_value=self.stop):
            with self.assertRaises(f.Blocked):
                r._request("Clock")
        self.assertEqual((r.calls,r.quota_reason),(2,"expired_reset"))
