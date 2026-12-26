import copy
from datetime import datetime
import unittest
from portfolio_engine.paper import nvtk_ofz_reference as m
from portfolio_engine.paper import finam_forward_observation as s
def clock(x):return datetime.fromisoformat(x)
def pair(day,ofz=100):
    q={"items":[{"symbol":"NVTK@MISX","bid":100,"ask":100.1,"last":100.05,"as_of":day+"T19:04:00+03:00"},
     {"symbol":"MCFTR@RTSX","last":5000,"as_of":day+"T19:00:00+03:00"}],"meta":{"is_delayed":False}}
    now=clock(day+"T19:05:00+03:00")
    mark=s.capture(q,day,now)
    q["items"].append({"symbol":"RGBITR@RTSX","last":ofz,"as_of":day+"T19:04:30+03:00"})
    return q,mark,now
class TestOFZ(unittest.TestCase):
 def test_capture_compare(self):
    qa,a,ta=pair("2026-12-28",100)
    qb,b,tb=pair("2027-01-28",102)
    ca=m.capture(qa,a,ta);cb=m.capture(qb,b,tb)
    r=m.compare(a,b,ca,cb,tb)
    self.assertEqual(r["ofz_gross_benchmark_bp"],"1.00")
    self.assertIsNone(r["secondary_relative_ofz_bp"])
    self.assertFalse(r["trade_enabled"])
 def test_stale(self):
    q,a,t=pair("2026-12-28");q["items"][2]["as_of"]="2026-12-27T18:59:00+03:00"
    with self.assertRaises(ValueError):m.capture(q,a,t)
 def test_mismatch(self):
    q,a,t=pair("2026-12-28");q["items"][0]["ask"]=100.2
    with self.assertRaises(ValueError):m.capture(q,a,t)
 def test_missing(self):
    q,a,t=pair("2026-12-28");q["items"].pop()
    with self.assertRaises(ValueError):m.capture(q,a,t)
 def test_no_late_capture(self):
    q,a,t=pair("2026-12-28")
    with self.assertRaises(ValueError):m.capture(q,a,clock("2026-12-28T19:07:00+03:00"))
 def test_modified(self):
    q,a,t=pair("2026-12-28");c=m.capture(q,a,t);c["benchmark"]["last"]="50"
    with self.assertRaises(ValueError):m.validate(c,a,t)
 def test_equality_not_riskfree(self):
    q,a,t=pair("2026-12-28");q2,b,t2=pair("2027-01-28")
    r=m.compare(a,b,m.capture(q,a,t),m.capture(q2,b,t2),t2)
    self.assertFalse(r["ofz_is_risk_free"])
    self.assertFalse(r["benchmark_costs_included"])
if __name__=="__main__":unittest.main()
