import unittest
from datetime import datetime, timedelta
from .model import MSK
from .multigroup import GROUPS, ALL_SYMBOLS, classify_all, classify_group, current_cut, guidance
from .observe_v2 import parse_bars

NOW=datetime(2026,12,24,14,15,tzinfo=MSK)

def sample():
    data={s:{} for s in ALL_SYMBOLS}
    start=NOW.date()-timedelta(days=35)
    for name,g in GROUPS.items():
        prices={s:100. for s in g["symbols"]}
        for i in range(36):
            d=start+timedelta(days=i)
            if d.weekday()>4: continue
            for j,s in enumerate(g["symbols"]):
                previous=prices[s]
                delta=(.002 if i%2 else -.002)
                if d==NOW.date():
                    delta={"equities":.025,"metals":.04,"energy":-.035,"fx":-.02}[name]
                for h in range(9,19):
                    t=datetime.combine(d,datetime.min.time(),MSK).replace(hour=h)
                    data[s][t]=previous*(1+delta*(h-8)/10)
                prices[s]=previous*(1+delta)
    return data

class MultiGroupTests(unittest.TestCase):
    def test_independent_directions(self):
        r=classify_all(sample(),NOW)
        self.assertEqual(r["valid_groups"],4)
        self.assertEqual(r["groups"]["equities"]["regime"],"TREND_UP")
        self.assertEqual(r["groups"]["metals"]["regime"],"TREND_UP")
        self.assertIn(r["groups"]["energy"]["regime"],("TREND_DOWN","PANIC"))
        self.assertIn(r["groups"]["fx"]["regime"],("TREND_DOWN","PANIC"))
        self.assertFalse(r["automatic_switching"])
        self.assertFalse(r["trading_enabled"])

    def test_missing_energy_does_not_inherit_equities(self):
        d=sample()
        del d[GROUPS["energy"]["symbols"][0]][NOW.replace(hour=13,minute=0)]
        r=classify_all(d,NOW)
        self.assertEqual(r["groups"]["energy"]["regime"],"UNKNOWN")
        self.assertEqual(r["groups"]["energy"]["coverage"],2)
        self.assertEqual(r["groups"]["energy"]["strategy_guidance"]["watch"],[])
        self.assertEqual(r["groups"]["equities"]["regime"],"TREND_UP")

    def test_future_bars_cannot_change_regime(self):
        d=sample()
        a=classify_all(d,NOW)
        for t in ALL_SYMBOLS:
            d[t][NOW.replace(hour=16,minute=0)]=.001
        self.assertEqual(a,classify_all(d,NOW))

    def test_preopen_and_first_complete_bar(self):
        self.assertIsNone(current_cut(NOW.replace(hour=9,minute=59)))
        self.assertEqual(current_cut(NOW.replace(hour=10,minute=0)).hour,9)
        self.assertEqual(classify_all(sample(),NOW.replace(hour=9))["valid_groups"],0)

    def test_roll_guard(self):
        future=datetime(2027,1,25,14,15,tzinfo=MSK)
        result=classify_group({},"energy",future)
        self.assertIn("NGF7@RTSX", result["near_expiry"])
        self.assertFalse(result["classification_valid"])

    def test_valid_bar_parsing(self):
        b={"timestamp":"2026-12-24T13:00:00+03:00","volume":{"value":"10"},"close":{"value":"100"}}
        self.assertEqual(len(parse_bars([b],NOW)),1)
        self.assertEqual(parse_bars([dict(b,timestamp="2026-12-24T14:00:00+03:00")],NOW),{})
        with self.assertRaises(ValueError):parse_bars([b,b],NOW)

    def test_guidance_not_signal(self):
        self.assertEqual(guidance("PANIC")["watch"],[])
        self.assertEqual(guidance("MIXED")["bias"],"OBSERVE")
        self.assertIn("ORB LONG",guidance("TREND_UP")["watch"])

if __name__=="__main__":unittest.main()
