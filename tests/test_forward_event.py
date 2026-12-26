import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from portfolio_engine.fundamentals import sber_disclosure as s
from portfolio_engine.paper import forward_event as e


def fixture(day, price, index):
    pair = {}
    for symbol, value in [("NVTK", price), ("MCFTR", index)]:
        board = "TQBR" if symbol == "NVTK" else "SNDX"
        raw = json.dumps({"history": {
            "columns":["TRADEDATE","SECID","BOARDID",e.FIELDS[symbol][1]],
            "data":[[day, symbol, board, value]]}})
        mark = e.read_mark(symbol, day, raw.encode(), e.parse_clock(day+"T18:00:00Z"))
        pair[symbol] = dict(raw=raw, mark=mark)
    return pair


class Disclosure(unittest.TestCase):
    def test_extract(self):
        rec = s.reviewed()
        self.assertFalse(rec["raw_original_verified"])
        self.assertEqual(rec["sources"][-1]["facts"]["published"], "2026-12-09")
        self.assertEqual(rec["december_nowcast"]["base"], "141.2598")
        self.assertEqual(rec["FY_nowcast"]["base"], "1977.8598")
        self.assertEqual(rec["december_nowcast"]["recent"], "168.5")

    def test_spod(self):
        row = s.strict_json((s.ROOT/"sber-excerpts.json").read_bytes())[0]
        text = " ".join(row.values())
        for k in ("РПБУ", "СПОД", "125,9", "млрд"):
            with self.assertRaises(ValueError):
                s.parse("fy", text.replace(k, "?").encode(), row["observed"])

    def test_conditional_result(self):
        raw = ("20.01.2027 ПАО Сбербанк по РПБУ за 12 месяцев 2026 года млрд руб "
               "12М 2026 (без учета СПОД) декабрь 2026 (без учета СПОД) "
               "Чистая прибыль 1 976,6 140,0 0%").encode()
        meta = dict(url="https://www.e-disclosure.ru/portal/event.aspx?EventId=synthetic",
                    first_release=True, same_basis=True, pin=s.PIN, published="2027-01-20T16:00:00Z",
                    observed="2027-01-21T12:00:00Z", sha256=s.hashlib.sha256(raw).hexdigest())
        now=s.parse_clock(meta["observed"])
        self.assertEqual(s.score(meta,raw,now)["december_errors"]["base"],"1.2598")
        for old in ["СПОД","РПБУ","1 976,6"]:
            bad=raw.replace(old.encode(),b"invalid")
            with self.assertRaises(ValueError):
                s.score(dict(meta,sha256=s.hashlib.sha256(bad).hexdigest()),bad,now)

    def test_domain(self):
        with self.assertRaises(ValueError):
            s.fetch("https://www.e-disclosure.ru/portal/unknown")
        with patch.object(s, "fetch", side_effect=TimeoutError):
            self.assertEqual(s.inspect("nov")["status"], "unavailable")


class Study(unittest.TestCase):
    def setUp(self):
        self.a = fixture("2026-12-28",100,1000)
        self.b = fixture("2027-01-28",110,1020)
        self.doc = b"synthetic"
        self.now = e.parse_clock("2027-01-29T00:00:00Z")
        self.info = dict(url="https://www.moex.com/synthetic", registration=e.PIN,
                         ticker="NVTK", from_exclusive="2026-12-28", through="2027-01-28",
                         currency="RUB", no_splits=True, reviewed_complete=True,
                         observed=self.now.isoformat(), gross_per_share="2",
                         sha256=e.hashlib.sha256(self.doc).hexdigest())

    def test_registration_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(e,"utc",return_value=e.parse_clock("2026-12-26T10:00:00Z")), patch.object(e,"capture") as capture:
            root = Path(tmp)
            for _ in range(2):
                self.assertEqual(e.run(root), ("entry_date","pending"))
            capture.assert_not_called()
            path, = root.rglob("*.json")
            path.write_text("{}")
            with self.assertRaises(ValueError):
                e.run(root)

    def test_missed_window(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(e,"utc",return_value=self.now):
            self.assertEqual(e.run(Path(tmp)), ("entry_date","unverified_missed_window"))

    def test_times(self):
        for when in ["2026-12-25T12:00:00Z","2026-12-28T16:59:00Z","2027-01-01T00:00:00Z"]:
            with self.assertRaises(ValueError):
                e.read_mark("NVTK","2026-12-28",self.a["NVTK"]["raw"].encode(),e.parse_clock(when))

    def test_incomplete(self):
        with self.assertRaises(ValueError):
            e.validate({"NVTK":self.a["NVTK"]},"2026-12-28",self.now)
        self.a["NVTK"]["mark"]["value"]="101"
        with self.assertRaises(ValueError):
            e.validate(self.a,"2026-12-28",self.now)

    def test_costs(self):
        out=e.evaluate(self.a,self.b,self.info,self.doc,self.now)
        for key, value in dict(gross="6",commission="0.042",spread="0.063",net="5.895",
                               passive="1",vs_index="4.895").items():
            self.assertEqual(e.D(out[key]), e.D(value))

    def test_corporate_actions(self):
        for key,value in [("no_splits",False),("currency","USD"),("reviewed_complete",False),
                          ("observed","2027-01-30T12:00:00Z"),("gross_per_share","-1")]:
            with self.assertRaises(ValueError):
                e.evaluate(self.a,self.b,dict(self.info,**{key:value}),self.doc,self.now)

    def test_staged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pair in (self.a,self.b):
                when = e.parse_clock(pair["NVTK"]["mark"]["observed"])
                with patch.object(e,"utc",return_value=when), patch.object(e,"capture",side_effect=lambda symbol,day:pair[symbol]):
                    state = e.run(root)
            self.assertEqual(state, ("dividends","unverified"))
            self.assertEqual(len(list(root.rglob("*.json"))), 3)
