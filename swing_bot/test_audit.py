import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from . import archive
from .engine import Book, run
from .fixture import START_AT, demo, q, step


class Audit(unittest.TestCase):
    def setUp(self):
        self.p = demo()
        self.steps = self.p["steps"]
        del self.steps[3:]

    def model(self, mode="intraday"):
        return run(self.p)["models"][mode]

    def test_future_session(self):
        for bar in self.steps[0]["frames"]["TESTL"]["intraday"]:
            bar["session"] += 1
        self.assertEqual(self.model()["opens"], 1)

    def test_daily_still_open(self):
        for bar in self.steps[0]["frames"]["TESTL"]["medium_2_8w"]:
            bar["session"] += 1
        self.assertEqual(self.model("medium_2_8w")["opens"], 1)

    def test_skipped_hourly_session(self):
        for bar in self.steps[0]["frames"]["TESTL"]["short_1_5"][:-5]:
            bar["session"] -= 1
        self.assertEqual(self.model("short_1_5")["opens"], 1)

    def test_close_clock(self):
        self.steps[2]["minutes_to_close"] = 300
        with self.assertRaisesRegex(ValueError, "session_clock"):
            run(self.p)

    def test_no_backdated_revision_exit(self):
        s = self.steps[2]
        s["idea_updates"] = {"TESTL":dict(self.p["ideas"]["TESTL"], thesis="INVALID", known_at=s["at"])}
        s["quotes"]["TESTL"]["at"] = (START_AT+timedelta(minutes=349)).isoformat()
        self.assertEqual(self.model("short_1_5")["unresolved"], 1)

    def test_missing_mark_blocks_other_entry(self):
        self.steps[1]["frames"]["TESTS"] = self.steps[0]["frames"].pop("TESTS")
        self.steps[2] = step(START_AT+timedelta(minutes=2),100,358)
        del self.steps[2]["quotes"]["TESTL"]
        self.assertEqual(self.model()["opens"], 1)

    def test_recall(self):
        self.steps[2]["quotes"]["TESTS"]["synthetic_borrow_shares"] = 0
        self.assertEqual(self.model("short_1_5")["closes"], 1)

    def test_lot_change(self):
        self.steps[1]["quotes"]["TESTL"]["lot"] = 2
        self.assertEqual(self.model()["opens"], 1)

    def test_short_reserve_at_ask(self):
        b = Book("intraday", cash=10077, positions={"Y": {"qty":100}}, marks={"Y":q(START_AT)})
        self.assertFalse(b.enter("X",dict(direction="SHORT", risk=1,reward=2),
                                 dict(q(START_AT),ask=10025,bid=9975),START_AT,100))

    def test_async_benchmark(self):
        self.steps[-1]["benchmark"].update(at=(START_AT+timedelta(minutes=349)).isoformat(),stock=200000)
        self.assertIsNone(run(self.p)["benchmarks"]["synthetic_stock_proxy_gross_bp"])

    def test_journal_false_is_not_zero(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"journal"
            cmd = [sys.executable,"-B","-m","swing_bot","demo","--output",str(path)]
            subprocess.check_output(cmd)
            path.write_text(path.read_text().replace('"trade_enabled": false','"trade_enabled": 0'))
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode, 0)

    def test_only_hashed_bytes_parsed(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"zip"
            with ZipFile(path,"w") as z:
                z.writestr(archive.MEMBER,'{"research_only":false}')
            raw = path.read_bytes()
            def swap(data):
                path.write_bytes(b"changed")
                return sha256(data)
            with patch.object(archive,"PIN",sha256(raw).hexdigest()), patch.object(archive,"sha256",swap):
                with self.assertRaisesRegex(ValueError,"archive_scope"):
                    archive.audit(path)

    def test_gap_after_unpriced_close(self):
        self.steps[2]["quotes"] = {}
        self.steps.append(step(START_AT+timedelta(days=3),101,360,price=11000))
        book = self.model()
        self.assertEqual(book["unresolved"],0)
        self.assertEqual([t["price_kop"] for t in book["trades"] if t["action"]=="CLOSE"],
                         [10999,11001])
        self.assertFalse(book["drawdown_complete"])

    def test_partial_recall_stays_due(self):
        self.steps[-1]["quotes"]["TESTS"].update(synthetic_borrow_shares=0,depth_lots=1)
        self.steps.append(step(START_AT+timedelta(days=1),101,360))
        book = self.model("medium_2_8w")
        self.assertEqual(book["partial_closes"],1)
        self.assertEqual(book["closes"],1)
        self.assertEqual(book["trades"][-1]["reason"],"borrow_recall")
        changes = sum((1 if t["direction"]=="LONG" else -1) *
                      (1 if t["action"]=="OPEN" else -1)*t["shares"]*t["price_kop"]
                      for t in book["trades"])
        self.assertEqual(book["cash_kop"],book["start_kop"]-changes-book["fee_kop"]-book["short_borrow_kop"])
