from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest

from portfolio_engine.paper import benchmark_sync as sync

NOW = datetime(2026,12,20,tzinfo=timezone.utc)


def sample(now, price=100):
    at = now.isoformat()
    book = dict(last=at, initial="1000", equity="1000", cash="900", fills=[dict(id="start")],
                valuation_complete=True, stale_marks=[], positions={"TEST":dict(qty=1,mark="100",
                mark_at=at,mark_fresh=True,mark_quality="execution_fresh")})
    q = dict(symbol="TEST", currency="RUB", unit="share",source="FINAM",
             bid="100", ask="100.1", timestamp=at, bid_at=at,ask_at=at,known_at=at)
    idx = dict(symbol="MCFTR", currency="RUB", source="MOEX", unit="points",
               kind="total_return",price=price,at=at,known_at=at)
    return idx, book, {"TEST":q}


def proof(data, prior=None, basis="exit"):
    idx,b,q = data
    key = sync.binding("series1",NOW.isoformat(),b["last"],basis,"MCFTR",idx,q,
                       {t:p["qty"] for t,p in b["positions"].items()},b["initial"],b["fills"][0]["id"],b["cash"],b["equity"])
    return sync.Receipt("series1",NOW.isoformat(),key,"no_external_flows",
                        sync.fingerprint([prior["baseline"],prior["latest"]]) if prior else "")


def evaluate(data, prior=None, receipt=None):
    return sync.compare("MCFTR",*data,data[1]["last"],"exit",receipt or proof(data,prior),prior)


class Paired(unittest.TestCase):
    def test_two_edges_and_repeat(self):
        start=evaluate(sample(NOW))
        self.assertEqual(start["status"],"baseline")
        self.assertNotIn("index_return",start)
        end=sample(NOW+timedelta(seconds=5),105)
        result=evaluate(end,start)
        self.assertTrue(result["synchronous"])
        self.assertEqual(result["index_return"],"0.05")
        self.assertEqual(result,evaluate(end,result))
        for now in (NOW, NOW+timedelta(seconds=5)):
            self.assertFalse(evaluate(sample(now,104),result)["synchronous"])

    def test_invalid_at_either_edge(self):
        for seconds in (0,300):
            now=NOW+timedelta(seconds=seconds)
            prior=evaluate(sample(NOW)) if seconds else None
            stale=(now-timedelta(seconds=121)).isoformat()
            future=(now+timedelta(seconds=1)).isoformat()
            for target,key,val in [
                (0,"currency","USD"),(0,"symbol","IMOEX"),(0,"kind","price"),
                (0,"known_at",future),(0,"known_at",stale),(0,"at",future),(0,"at",stale),
                (0,"at","2026-12-20"),(0,"source","unknown"),(0,"price","NaN"),
                (1,"valuation_complete",False),(1,"cash","901"),
                (2,"bid_at",stale),(2,"ask_at",future),(2,"timestamp",None),
                (2,"symbol","OTHER"),(2,"unit","lots"),(2,"source","MOEX"),
                (2,"known_at",future),(2,"ask","99")]:
                with self.subTest(edge=seconds,key=key):
                    data=sample(now)
                    (data[2]["TEST"] if target==2 else data[target])[key]=val
                    result=evaluate(data,prior)
                    self.assertEqual(result["status"],"comparison_blocked")
                    self.assertNotIn("excess_pct_points",result)

    def test_immutable_bad_start(self):
        data=sample(NOW)
        data[0]["at"]=(NOW-timedelta(days=3)).isoformat()
        first=evaluate(data)
        end=sample(NOW+timedelta(seconds=5),105)
        self.assertFalse(evaluate(end,first)["synchronous"])
        self.assertEqual(evaluate(end)["reason"],"missing_start")

    def test_missing_and_tampering(self):
        d=sample(NOW)
        start=evaluate(d)
        self.assertFalse(evaluate((None,*d[1:]))["synchronous"])
        self.assertFalse(evaluate((*d[:2],{}))["synchronous"])
        end=sample(NOW+timedelta(minutes=5))
        r=proof(end,start)
        for receipt in (replace(r,series="wrong"),replace(r,digest="bad"),replace(r,history="")):
            self.assertFalse(evaluate(end,start,receipt)["synchronous"])
        start["baseline"]["equity"]="1001"
        self.assertFalse(evaluate(end,start,r)["synchronous"])

    def test_capital_or_ledger_change(self):
        first=evaluate(sample(NOW))
        for k,v in (("initial","1001"),("fills",[{"id":"other"}])):
            end=sample(NOW+timedelta(minutes=1))
            end[1][k]=v
            self.assertFalse(evaluate(end,first)["synchronous"])

    def test_external_flows_and_unknown(self):
        d=sample(NOW)
        for flow in ("deposit","withdrawal","unknown"):
            r=replace(proof(d),flows=flow)
            self.assertEqual(evaluate(d,receipt=r)["reason"],"flows")

    def test_max_age_boundary(self):
        d=sample(NOW)
        d[0]["at"]=(NOW-timedelta(seconds=120)).isoformat()
        self.assertEqual(evaluate(d)["status"],"baseline")

    def test_no_yield_substitution(self):
        for symbol in ("RUSFAR","OFZ","USD","CASH"):
            r=sync.compare(symbol,*sample(NOW),NOW.isoformat(),"exit",None,None)
            self.assertEqual(r["status"],"comparison_blocked")

    def test_overlap(self):
        first=evaluate(sample(NOW))
        end=sample(NOW+timedelta(seconds=5))
        end[0]["at"]=NOW.isoformat()
        self.assertEqual(evaluate(end,first)["reason"],"overlap_or_reverse")

class Experimental(unittest.TestCase):
    def pair(self,d,prior=None):
        from portfolio_engine.paper.quality_report import benchmarks
        idx,b,q=d
        return benchmarks(b,b["last"],{"MCFTR":idx},{"benchmarks":{"MCFTR":prior}},
                          quotes=q,receipts={"MCFTR":proof(d,prior)})["MCFTR"]

    def test_skew_418(self):
        d=sample(NOW)
        old=(NOW-timedelta(seconds=299)).isoformat()
        future=(NOW+timedelta(seconds=119)).isoformat()
        d[0].update(at=future,known_at=future)
        d[1]["positions"]["TEST"].update(mark_at=old,mark_quality="valuation_only")
        d[2]["TEST"].update(timestamp=old,bid_at=old,ask_at=old)
        self.assertEqual(self.pair(d)["status"],"comparison_blocked")

    def test_quality_positive(self):
        d=sample(NOW)
        original=deepcopy(d)
        first=self.pair(d)
        self.assertEqual(original,d)
        self.assertTrue(self.pair(sample(NOW+timedelta(seconds=5),105),first)["synchronous"])
