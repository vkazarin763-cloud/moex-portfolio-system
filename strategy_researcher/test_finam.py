import unittest
from datetime import datetime,timedelta,timezone
from .finam import parse_quote,parse_bars

def dec(v):return {'value':str(v)}
def quote(symbol,t):return {'symbol':symbol,'quote':{'symbol':symbol,'timestamp':t.isoformat(),'ask_time':t.isoformat(),'bid_time':t.isoformat(),'ask':dec(100.1),'bid':dec(100),'bid_size':dec(100),'ask_size':dec(100)}}

class FinamTests(unittest.TestCase):
    def test_quote_requires_actual_side_times(self):
        t=datetime(2026,12,28,7,5,tzinfo=timezone.utc); start=t-timedelta(minutes=2); end=t+timedelta(minutes=1)
        q=quote('SBER@MISX',t); self.assertEqual(parse_quote(q,'SBER@MISX',t,start,end)['bid'],100)
        q['quote']['ask_time']=(t-timedelta(seconds=31)).isoformat()
        with self.assertRaises(ValueError):parse_quote(q,'SBER@MISX',t,start,end)
        q=quote('SBER@MISX',t+timedelta(seconds=1))
        with self.assertRaises(ValueError):parse_quote(q,'SBER@MISX',t,start,end)
        with self.assertRaises(ValueError):parse_quote(quote('SBER@MISX',t),'SBER@MISX',end,start,end)
        q=quote('SBER@MISX',t);q['quote']['bid']=dec(101)
        with self.assertRaises(ValueError):parse_quote(q,'SBER@MISX',t,start,end)
    def test_skip_partial_require_previous(self):
        def bar(d):return {'timestamp':d+'T00:00:00Z','open':dec(100),'high':dec(102),'low':dec(99),'close':dec(101),'volume':dec(1000)}
        now=datetime(2026,12,28,7,tzinfo=timezone.utc); r={'symbol':'SBER@MISX','bars':[bar('2026-12-25'),bar('2026-12-28')]}
        self.assertEqual([x.day for x in parse_bars(r,'SBER@MISX','2026-12-25',now)],['2026-12-25'])
        with self.assertRaises(ValueError):parse_bars(r,'SBER@MISX','2026-12-27',now)
        r['bars'].append(bar('2026-12-25'))
        with self.assertRaises(ValueError):parse_bars(r,'SBER@MISX','2026-12-25',now)
