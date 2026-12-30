"""Manufactured REST shapes and private offline CLI. No provider calls."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock
from . import finam_input as f
from portfolio_engine.execution.finam_readonly import FinamReadOnlyClient, FinamAPIError

ACCOUNT = "PRIVATE_CANARY"
SYMBOL = "TEST@MISX"


def v(x):
    return {"value":str(x)}


def packet(now):
    t = now.isoformat()
    earlier = (now-f.timedelta(seconds=2)).isoformat()
    order = dict(account_id=ACCOUNT, symbol=SYMBOL, quantity=v(10), side="SIDE_BUY",
                 type="ORDER_TYPE_LIMIT", limit_price=v(11))
    event = dict(order=order, order_id="a", transact_at=earlier, status="ORDER_STATUS_PARTIALLY_FILLED",
                 initial_quantity=v(10), executed_quantity=v(4), remaining_quantity=v(6))
    trade = dict(account_id=ACCOUNT, symbol=SYMBOL, trade_id="b", order_id="a", price=v(10),
                 size=v(4), side="SIDE_BUY", timestamp=earlier, currency="RUB",
                 commission=dict(value=v("0.01"),currency="RUB"))
    book = dict(account_id=ACCOUNT,status="ACTIVE",type="BROKER",equity=v(99000),
                cash=[dict(currency_code="RUB",units="5",nanos=500000000)],
                portfolio_mc=dict(available_cash=v(90000),initial_margin=v(1),maintenance_margin=v(2)),
                positions=[dict(symbol=SYMBOL,quantity=v(10))])
    params = dict(account_id=ACCOUNT,symbol=SYMBOL,is_tradable=True,trade_lot_size="2")
    q = dict(symbol=SYMBOL,timestamp=t,bid_time=t,ask_time=t,bid=v(10),ask=v(11),
             bid_size=v(10),ask_size=v(20),is_data_snapshot=False)
    parts = [book,dict(orders=[event]),dict(trades=[trade]),params,dict(symbol=SYMBOL,quote=q)]
    return dict(schema="finam-read/1", start=(now-f.timedelta(days=1)).isoformat(), end=t,
                reads={m:dict(at=t,body=b) for m,b in zip(f.METHODS,parts)})


def head(raw, seq=1, previous=f.state.ZERO):
    return f.canonical(dict(account=ACCOUNT,symbol=SYMBOL,sha256=f.digest(raw),seq=seq,previous=previous))


class Input(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd=Path(tmp.name)
        self.root=self.cwd/"store"
        self.now=f.clock()
        self.p=packet(self.now)
        self.book,self.orders,self.trades,self.params,self.quote=[x["body"] for x in self.p["reads"].values()]

    def read(self):
        return f.normalize(f.canonical(self.p), ACCOUNT, SYMBOL, self.now)

    def test_mixed(self):
        r=self.read()
        self.assertEqual(r["cash"]["RUB"],[5.5])
        self.assertEqual(r["journal"]["a"]["pending"],6)
        self.assertEqual(r["reported"][SYMBOL],10)
        self.assertIsNone(r["settled_own_cash"])
        self.assertIsNone(r["actual"])

    def test_cancel(self):
        self.orders["orders"][0]["status"]="ORDER_STATUS_CANCELED"
        self.assertEqual(self.read()["journal"]["a"]["pending"],0)

    def test_bad(self):
        for obj,k,val in [(self.book,"account_id","else"),(self.book,"cash",{}),
                (self.book,"equity",v("NaN")),(self.book["cash"][0],"nanos",-1),
                (self.params,"account_id","other"),(self.params,"trade_lot_size","0"),
                (self.orders["orders"][0],"remaining_quantity",v(8)),
                (self.orders["orders"][0],"status","ORDER_STATUS_PENDING_CANCEL"),
                (self.trades["trades"][0],"size",v(3)),(self.trades["trades"][0],"currency","USD"),
                (self.trades["trades"][0],"account_id","other"),
                (self.quote["quote"],"ask_size",v(0)),(self.quote["quote"],"bid",v(11)),
                (self.quote["quote"],"ask_time",self.p["start"]),
                (self.quote["quote"],"timestamp",(self.now+f.timedelta(seconds=1)).isoformat())]:
            old=obj[k]
            obj[k]=val
            with self.subTest(field=k), self.assertRaises(ValueError):
                self.read()
            obj[k]=old

    def test_missing(self):
        del self.book["cash"][0]["nanos"]
        self.assertRaises(KeyError,self.read)

    def test_coverage(self):
        self.trades["next_cursor"]="more"
        self.assertRaises(ValueError,self.read)
        del self.trades["next_cursor"]
        self.trades["trades"]*=2
        self.assertRaises(ValueError,self.read)
        self.trades["trades"]*=50
        self.assertRaises(ValueError,self.read)

    def test_old(self):
        self.now+=f.timedelta(seconds=30)
        self.assertRaises(ValueError,self.read)

    def test_sequence(self):
        f.initialize(self.root)
        raw=f.canonical(self.p)
        self.assertRaises(ValueError,f.inspect,raw,head(raw,2),self.root,self.now)
        f.inspect(raw,head(raw),self.root,self.now)
        self.assertRaises(ValueError,f.inspect,raw,head(raw),self.root,self.now)
        later=self.now+f.timedelta(seconds=1)
        second=f.canonical(packet(later))
        self.assertRaises(ValueError,f.inspect,second,head(second,2),self.root,later)
        f.inspect(second,head(second,2,f.digest(raw)),self.root,later)
        self.assertRaises(ValueError,f.inspect,raw,head(raw),self.root,later)

    def test_cli(self):
        self.book["cash"]*=2
        self.trades.clear()
        env=dict(os.environ,PYTHONPATH=str(Path.cwd())+os.pathsep+os.environ.get("PYTHONPATH",""))
        cmd=[sys.executable,"-B","-m","allocation.finam_input"]
        subprocess.run(cmd+["--init"],cwd=self.cwd,env=env,check=True)
        raw=f.canonical(self.p)
        for data,code in ((raw+b" ",3),(raw,2),(raw,3)):
            (self.cwd/"head").write_bytes(head(raw))
            r=subprocess.run(["bash","-c",'exec "$@" 3<head',"offline",*cmd],input=data,
                             cwd=self.cwd,env=env,capture_output=True)
            self.assertEqual(r.returncode,code)
            self.assertNotIn(ACCOUNT.encode(),r.stdout+r.stderr)
            self.assertIn(b"BLOCKED",r.stdout)
            if code==2:
                self.assertIn(b"cash_rows_ambiguous",r.stdout)
                self.assertIn(b"trades_missing",r.stdout)
            self.assertFalse(r.stderr)

    def prepare(self, status=200):
        f.budget.initialize(self.root)
        n=int(time.time())
        self.cfg=f.canonical(dict(provider="finam",start=n,known=n,stop=n+120,metadata="a"*64,
            calls=5,tokens=0,routes={"trade-api:"+m:dict(calls=1,tokens=0,billing="free_only")
                                    for m in f.METHODS}))
        self.http=Mock()
        responses=[]
        for row in self.p["reads"].values():
            response=Mock(status_code=status)
            response.iter_content.return_value=[f.canonical(row["body"])]
            from contextlib import nullcontext
            responses.append(nullcontext(response))
        self.http.request.side_effect=responses
        self.client=FinamReadOnlyClient("mock",session=self.http)
        self.client._access_token="mock"
        self.client._account_ids=(ACCOUNT,)
        self.client._readonly=True

    def collect(self):
        return f.capture(self.client,ACCOUNT,SYMBOL,self.root,self.cfg,f.digest(self.cfg))

    def test_capture(self):
        self.prepare()
        self.collect()
        self.assertRaises(ValueError,self.collect)
        self.assertEqual(self.http.request.call_count,5)
        for call in self.http.request.call_args_list:
            self.assertEqual(call.args[0],"GET")
            self.assertTrue(call.args[1].startswith("https://api.finam.ru/v1/"))
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertTrue(call.kwargs["verify"])

    def test_429(self):
        self.prepare(429)
        for _ in range(2):
            self.assertRaises(ValueError,self.collect)
        self.assertEqual(self.http.request.call_count,1)

    def test_routes(self):
        self.prepare()
        for method in ("POST","DELETE","CancelOrder","https://example.org"):
            with self.assertRaises(FinamAPIError) as e:
                self.client.reconciliation_get(method,ACCOUNT,SYMBOL,self.now-f.timedelta(days=1),
                                               self.now,Mock(),Mock())
            self.assertNotIn(ACCOUNT,str(e.exception))
        self.client._readonly=False
        self.assertRaises(ValueError,self.collect)
        self.http.request.assert_not_called()

    def test_wrong_host(self):
        self.assertRaises(ValueError,FinamReadOnlyClient,"mock",base_url="https://example.org")

    def test_timeout_redaction(self):
        self.prepare()
        self.http.request.side_effect=TimeoutError(ACCOUNT)
        with self.assertRaises(ValueError) as err:
            self.collect()
        self.assertNotIn(ACCOUNT,str(err.exception))
        self.assertIsNone(err.exception.__context__)
        self.assertEqual(self.http.request.call_count,1)

    def test_redirect(self):
        self.prepare(302)
        self.assertRaises(ValueError,self.collect)
        self.assertEqual(self.http.request.call_count,1)

    def test_sync(self):
        self.p["reads"]["GetOrders"]["at"]=self.p["start"]
        self.assertRaises(ValueError,self.read)

    def test_pin(self):
        self.prepare()
        self.assertRaises(ValueError,f.capture,self.client,ACCOUNT,SYMBOL,self.root,self.cfg,"x"*64)
        self.http.request.assert_not_called()

    def summary(self):
        f.initialize(self.root)
        raw=f.canonical(self.p)
        r=f.inspect(raw,head(raw),self.root,self.now)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertFalse(r["draft"])
        return r

    def test_duplicate_currency(self):
        self.book["cash"].append(dict(currency_code="RUB",units="-2",nanos=0))
        private=self.read()
        self.assertEqual(private["cash"]["RUB"],[5.5,-2])
        self.assertIsNone(private["settled_own_cash"])
        r=self.summary()
        self.assertEqual((r["cash_rows"],r["currencies"]),(2,1))
        self.assertIn("cash_rows_ambiguous",r["issues"])

    def test_missing_not_zero(self):
        self.book["cash"]=[]
        del self.book["positions"]
        self.trades.clear()
        self.orders.clear()
        r=self.summary()
        self.assertTrue({"trades_missing","orders_missing","rub_missing","positions_missing"}<=set(r["issues"]))
        for k in ("pending_orders","cash_rows","matched_orders","reported_rows"):
            self.assertIsNone(r[k])

    def test_other_symbol(self):
        o=self.orders["orders"][0]
        self.orders["orders"].append(dict(o,order_id="other",
            order=dict(o["order"],symbol="OTHER@MISX",quantity=v(3)),
            initial_quantity=v(3),executed_quantity=v(1),remaining_quantity=v(2)))
        self.trades["trades"].append(dict(self.trades["trades"][0],trade_id="c",
                                          order_id="other",symbol="OTHER@MISX",size=v(1)))
        r=self.summary()
        self.assertEqual((r["selected_orders"],r["matched_orders"],r["pending_orders"]),(1,2,2))
        self.assertIn("other_instrument_terms_unknown",r["issues"])
        self.assertNotIn("OTHER",str(r))

    def test_collision(self):
        t=self.trades["trades"][0]
        t["symbol"]="OTHER@MISX"
        self.assertRaises(ValueError,self.read)
        t["symbol"]=SYMBOL
        t["size"]=v(6)
        self.assertRaises(ValueError,self.read)

    def test_short_history(self):
        self.trades["trades"][0]["size"]=v(2)
        r=self.summary()
        self.assertEqual(r["matched_orders"],0)
        self.assertIn("execution_window_incomplete",r["issues"])

    def test_absent_order(self):
        self.orders["orders"]=[]
        self.assertIn("trade_without_order",self.summary()["issues"])

    def test_limit(self):
        t=self.trades["trades"][0]
        self.trades["trades"]=[dict(t,trade_id=str(i),order_id="other") for i in range(100)]
        self.assertIn("trades_at_cap",self.summary()["issues"])

    def test_report_metadata(self):
        f.initialize(self.root)
        dates=dict(date_begin="2025-01-01",date_end="2025-01-31")
        info=dict(report_id="mock",status="SUCCESS",report_form="REPORT_FORM_LONG",
                  date_range=dates,account_id=ACCOUNT,url="PRIVATE_CANARY")
        self.p["report_info"]=dict(info=info)
        raw=f.canonical(self.p)
        trusted=dict(f.decode(head(raw)),report=dict(dates,report_id="mock"))
        self.assertRaises(ValueError,f.inspect,raw,head(raw),self.root,self.now)
        for change in (dict(account_id="other"),dict(status="PENDING"),dict(report_id="other"),
                       dict(date_range=dict(dates,date_begin="2025-01-02"))):
            bad=f.canonical(dict(self.p,report_info=dict(info=dict(info,**change))))
            expected=f.canonical(dict(trusted,sha256=f.digest(bad)))
            self.assertRaises(ValueError,f.inspect,bad,expected,self.root,self.now)
        result=f.inspect(raw,f.canonical(trusted),self.root,self.now)
        self.assertTrue(result["report_metadata_matched"])
        self.assertFalse(result["draft"])
        self.assertNotIn(ACCOUNT,str(result))
        self.assertIn("report_contents",result["unknown"])
