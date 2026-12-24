import unittest
from datetime import datetime,timedelta
from .model import MSK,SYMBOLS,label,classify
from .observe import parse_bars
from .attribution import attribute

NOW=datetime(2026,12,24,14,15,tzinfo=MSK)
def sample():
    data={s:{} for s in SYMBOLS}
    begin=NOW.date()-timedelta(days=28)
    price=100.
    for i in range(29):
        d=begin+timedelta(days=i)
        if d.weekday()>=5: continue
        previous=price
        for h in range(10,18):
            delta=.012 if d==NOW.date() else .002 if i%2 else -.002
            for s in SYMBOLS: data[s][datetime.combine(d,datetime.min.time(),MSK).replace(hour=h)]=previous*(1+delta*(h-9)/8)
        price=previous*(1+(.012 if d==NOW.date() else .002 if i%2 else -.002))
    return data

class RegimeTests(unittest.TestCase):
    def test_panic_recovery_and_trends(self):
        self.assertEqual(label(-.03,.1,.001,.005,-.003,.005),"PANIC")
        self.assertEqual(label(.011,.85,.001,.005,-.03,.005),"RECOVERY")
        self.assertEqual(label(.006,.85,.001,.005,.001,.005),"TREND_UP")
        self.assertEqual(label(-.006,.15,.001,.005,.001,.005),"TREND_DOWN")
        self.assertEqual(label(.0001,.50,.001,.005,.001,.005),"RANGE")
    def test_high_volatility_and_mixed(self):
        self.assertEqual(label(.001,.5,.02,.005,0,.005),"HIGH_VOLATILITY")
        self.assertEqual(label(.003,.5,.005,.005,0,.005),"MIXED")
    def test_latest_bar_classified_without_future(self):
        d=sample()
        a=classify(d,NOW)
        self.assertEqual(a["regime"],"TREND_UP")
        self.assertEqual(a["coverage"],12)
        for s in SYMBOLS:
            d[s][NOW.replace(hour=17,minute=0)]=.1
        self.assertEqual(classify(d,NOW),a)
    def test_stale_data_fails_closed(self):
        d=sample()
        t=NOW.replace(hour=13,minute=0)
        for s in SYMBOLS[:3]: del d[s][t]
        a=classify(d,NOW)
        self.assertEqual(a["regime"],"UNKNOWN")
        self.assertFalse(a["classification_valid"])
        self.assertEqual(a["coverage"],9)
    def test_preopen_unknown(self):
        self.assertFalse(classify(sample(),NOW.replace(hour=9))["classification_valid"])
    def test_parse_rejects_duplicate_and_unfinished(self):
        b={"timestamp":"2026-12-24T13:00:00+03:00","volume":{"value":"10"},"close":{"value":"101"}}
        self.assertEqual(parse_bars([b],NOW),{NOW.replace(hour=13,minute=0):101.})
        f=dict(b,timestamp="2026-12-24T14:00:00+03:00")
        self.assertEqual(parse_bars([f],NOW),{})
        with self.assertRaises(ValueError): parse_bars([b,b],NOW)
    def test_attribution_no_hindsight_dedup(self):
        snapshot={"as_of":"2026-12-24T12:05:00+03:00","bar_end":"2026-12-24T12:00:00+03:00","paper_only":True,"trading_enabled":False,"classification_valid":True,"regime":"TREND_UP"}
        row={"status":"closed","mode":"sample","observed_at":"2026-12-24T12:30:00+03:00","entry_at":"2026-12-24T13:00:00+03:00","net":10,"stress":2}
        state={"kind":"PAPER","day":"2026-12-24","cut":"2026-12-24T18:00:00+03:00","signals":{"one":row,"late":{"status":"late"}}}
        a=attribute([snapshot],[state,state])
        self.assertEqual(a["counts"],{"attributed":1,"late":1})
        self.assertEqual(a["by_strategy_regime"]["sample|TREND_UP"]["net_rub"],10)
        future=dict(snapshot,as_of="2026-12-24T13:01:00+03:00")
        self.assertEqual(attribute([future],[state])["counts"]["no_prior_regime"],1)
        self.assertFalse(attribute([snapshot],[dict(state,kind="TEST")])["by_strategy_regime"])
if __name__=="__main__": unittest.main()
