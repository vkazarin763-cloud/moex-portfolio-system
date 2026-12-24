import json
import unittest
from decimal import Decimal
from impulse_hunter.ws_book_adapter import decode

def envelope(books):
    return json.dumps({"type":"DATA","subscription_type":"ORDER_BOOK",
                       "payload":{"orderBook":books}})

def book(symbol="SBER@MISX"):
    return {"symbol":symbol,"isDataSnapshot":True,"rows":[
        {"price":{"value":"100.01"},"buySize":{"value":"2"},
         "timestamp":"2026-12-24T12:00:00.123Z","action":"ACTION_ADD"},
        {"price":{"value":"100.02"},"sellSize":{"value":"3"},
         "timestamp":"2026-12-24T12:00:00.123Z","action":2}]}

class DecoderTests(unittest.TestCase):
    def test_multiple_symbols(self):
        frames=decode(envelope([book(),book("GAZP@MISX")]),{"SBER@MISX","GAZP@MISX"})
        self.assertEqual(len(frames),2)
        self.assertEqual(frames[0][2][0][:4],("buy_size",Decimal("100.01"),Decimal("2"),2))
        self.assertTrue(frames[1][1])
    def test_unexpected_symbol(self):
        with self.assertRaises(ValueError):
            decode(envelope([book(),book("OTHER@MISX")]),{"SBER@MISX"})
    def test_ambiguous_side(self):
        b=book()
        b["rows"][0]["sellSize"]={"value":"1"}
        with self.assertRaises(ValueError):
            decode(envelope([b]),{"SBER@MISX"})
    def test_provider_error(self):
        with self.assertRaises(ValueError):
            decode('{"type":"ERROR"}',set())
    def test_event(self):
        self.assertEqual(decode('{"type":"EVENT"}',set()),[])
    def test_empty_snapshot(self):
        b=book()
        b["rows"]=[]
        self.assertEqual(decode(envelope([b]),{"SBER@MISX"}),[("SBER@MISX",True,[])])
    def test_string_payload(self):
        m=json.loads(envelope([book()]))
        m["payload"]=json.dumps(m["payload"])
        self.assertEqual(len(decode(json.dumps(m),{"SBER@MISX"})),1)
    def test_alias_conflict(self):
        b=book()
        b["is_data_snapshot"]=False
        with self.assertRaises(ValueError):
            decode(envelope([b]),{"SBER@MISX"})

if __name__=="__main__":
    unittest.main()
