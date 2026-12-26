import copy
import hashlib
import unittest
from datetime import datetime
from portfolio_engine.paper import finam_forward_observation as m
def clock(s):return datetime.fromisoformat(s)
def quotes(day):
    return {"items":[{"symbol":"NVTK@MISX","bid":100,"ask":100.1,"last":100.05,"as_of":day+"T19:04:00+03:00"},
             {"symbol":"MCFTR@RTSX","last":5000,"as_of":day+"T19:00:00+03:00"}],"meta":{"is_delayed":False}}
def marks(day):
    return m.capture(quotes(day),day,clock(day+"T19:05:00+03:00"))
class TestFinamSecondary(unittest.TestCase):
 def test_registered_source(self):
    r=m.registration()
    self.assertFalse(r["count_as_independent_hypothesis"])
    self.assertFalse(r["trade_enabled"])
 def test_capture(self):
    r=marks("2026-12-28")
    self.assertEqual(r["marks"]["stock"]["ask"],"100.1")
    self.assertFalse(r["trade_enabled"])
    self.assertEqual(m.validate(r,"2026-12-28",clock("2026-12-28T19:06:00+03:00")),r["marks"])
 def test_window(self):
    for t in ["18:59:59","19:20:01"]:
      with self.assertRaises(ValueError):m.capture(quotes("2026-12-28"),"2026-12-28",clock("2026-12-28T"+t+"+03:00"))
 def test_source_age(self):
    q=quotes("2026-12-28");q["items"][1]["as_of"]="2026-12-25T19:00:00+03:00"
    with self.assertRaises(ValueError): m.capture(q,"2026-12-28",clock("2026-12-28T19:05:00+03:00"))
 def test_delayed(self):
    q=quotes("2026-12-28");q["meta"]["is_delayed"]=True
    with self.assertRaises(ValueError):m.capture(q,"2026-12-28",clock("2026-12-28T19:05:00+03:00"))
 def test_bad_symbol_and_spread(self):
    q=quotes("2026-12-28");q["items"][0]["ask"]=105
    with self.assertRaises(ValueError):m.capture(q,"2026-12-28",clock("2026-12-28T19:05:00+03:00"))
    q=quotes("2026-12-28");q["items"][1]["symbol"]="IMOEX@RTSX"
    with self.assertRaises(ValueError):m.capture(q,"2026-12-28",clock("2026-12-28T19:05:00+03:00"))
 def test_modify_and_future(self):
    r=marks("2026-12-28");r["marks"]["stock"]["ask"]="1"
    with self.assertRaises(ValueError):m.validate(r,"2026-12-28",clock("2026-12-28T19:06:00+03:00"))
    with self.assertRaises(ValueError):m.validate(marks("2026-12-28"),"2026-12-28",clock("2026-12-28T19:03:00+03:00"))
 def test_compare(self):
    a=marks("2026-12-28");q=quotes("2027-01-28");q["items"][0].update(bid=111,ask=111.1,last=111.05);q["items"][1]["last"]=5050
    b=m.capture(q,"2027-01-28",clock("2027-01-28T19:05:00+03:00"))
    document=b"SYNTHETIC sample, not actual corporate evidence"
    review={"source_url":"https://www.novatek.ru/example","raw_sha256":hashlib.sha256(document).hexdigest(),
      "registration_sha256":m.PIN,"stock_symbol":"NVTK@MISX","interval":["2026-12-28","2027-01-28"],"currency":"RUB",
      "complete":True,"no_splits":True,"observed_at":"2027-01-28T19:06:00+03:00","gross_dividend_per_share":"0"}
    r=m.compare(a,b,review,document,clock("2027-01-28T19:07:00+03:00"))
    self.assertEqual(r["independent_hypothesis_count"],0)
    self.assertFalse(r["trade_enabled"])
    review["complete"]=False
    with self.assertRaises(ValueError):m.compare(a,b,review,document,clock("2027-01-28T19:07:00+03:00"))
if __name__=="__main__":unittest.main()
