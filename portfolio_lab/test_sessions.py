import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from .demo import fixture


def snapshot(day, minute=0):
    s = json.loads(json.dumps(fixture(minute)).replace("2025-01-15", f"2025-01-{day}"))
    s["calendar"] = dict(source="synthetic calendar", days={
        f"2025-01-{n}": [f"2025-01-{n}T09:00:00Z", f"2025-01-{n}T16:00:00Z"]
        if n in (17, 21, 22, 23) else None for n in range(17, 24)})
    return s


class Sessions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"snapshot.json"
        self.db = Path(tmp.name)/"journal.db"

    def step(self, data, failure=False):
        self.path.write_text(json.dumps(data))
        result = subprocess.run([sys.executable, "-B", "-m", "portfolio_lab",
                                 self.path, "--db", self.db], capture_output=True)
        if failure:
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_weekend_holiday_restart_gap(self):
        self.step(snapshot(17))
        before = self.step(snapshot(17, 1))["models"]["control"]
        for n in (18,19,20):
            closed = self.step(snapshot(n))
            self.assertEqual(closed["session"]["status"], "closed")
            self.assertIsNone(closed["models"]["control"]["net_pnl_rub"])
            self.assertEqual(closed["models"]["control"]["shares"], before["shares"])
        with sqlite3.connect(self.db) as c:
            c.execute("CREATE TRIGGER fail BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'stop'); END")
            self.step(snapshot(21), True)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM events").fetchone()[0], 5)
            c.execute("DROP TRIGGER fail")
        new = self.step(snapshot(21))
        self.assertEqual(new, self.step(snapshot(21)))
        self.assertTrue(new["session"]["changed"])
        self.assertEqual(new["session"]["previous"], "2025-01-17")
        row = new["models"]["control"]
        self.assertEqual(row["simulated_fills"], {})
        for k in ("cash_rub","shares","max_drawdown","turnover","net_pnl_rub"):
            self.assertEqual(row[k], before[k])
        self.assertEqual(new["start"], snapshot(17)["as_of"])
        gap = self.step(snapshot(23))
        self.assertEqual(gap["session"]["missed"], ["2025-01-22"])
        self.assertEqual(gap["session"]["valued"], 3)
        self.assertEqual(gap["models"]["control"]["simulated_fills"], {})
        self.assertEqual(gap["models"]["control"]["shares"], before["shares"])

    def test_legacy_untouched(self):
        with sqlite3.connect(self.db) as c:
            c.execute("CREATE TABLE events(t TEXT PRIMARY KEY, raw BLOB, state TEXT, report TEXT)")
        old = self.db.read_bytes()
        self.step(snapshot(17), True)
        self.assertEqual(old, self.db.read_bytes())

    def test_no_retro_fill_or_calendar_replacement(self):
        self.step(snapshot(17))
        later = snapshot(21)
        self.assertEqual(self.step(later)["models"]["control"]["simulated_fills"], {})
        invalid = snapshot(21, 1)
        invalid["calendar"]["days"]["2025-01-23"] = None
        self.step(invalid, True)
        stale = snapshot(21, 1)
        stale["assets"]["AAA"]["quote"]["at"] = snapshot(17)["as_of"]
        self.assertEqual(self.step(stale)["models"]["control"]["reason"], "quote_outside_session")
        self.assertEqual(self.step(snapshot(21,2))["models"]["control"]["simulated_fills"], {})
        self.step(snapshot(17, 2), True)

    def test_twenty_sessions(self):
        from .demo import forward
        for index, report in enumerate(forward(self.db)):
            n = index // 2
            self.assertEqual(report["session"]["elapsed_since_start"], n)
            if n in (5, 20):
                self.assertAlmostEqual(report["benchmarks"]["IMOEX"], n/100)
                self.assertGreater(report["models"]["control"]["turnover"], 0)
        self.assertEqual(index, 41)
        self.assertEqual(report["session"]["valued"], 21)

    def test_main_cycle_import(self):
        from datetime import datetime
        from .bridge import load_cycle, check_support
        now = datetime.fromisoformat("2025-01-17T11:00:00Z")
        hashes = dict.fromkeys(("market_packet","baseline","identity","versioned_checkpoint"), "a"*64)
        s = dict(research_only=True, trading_enabled=False, observed_at=now.isoformat(),
                 source_sha256=hashes, status="complete_within_limited_source_scope",
                 sources=dict(news=dict(status="complete", end=now.isoformat(),coverage={"AAA":{}})),
                 rows=[dict(tickers=["AAA"], financial_period_end="2024-09-30",
                            news_reporting_watch=[], index_document_watch=[], financial_fields_to_verify=[])])
        self.path.write_text(json.dumps(s))
        data = load_cycle(self.path, ["AAA"], now)
        self.assertFalse(data["decision_eligible"])
        self.assertEqual(load_cycle(self.path, ["BBB"], now)["status"], "unknown")
        self.assertEqual(load_cycle(self.path, ["AAA"], now.replace(hour=20))["status"], "stale")
        with self.assertRaises(ValueError):
            load_cycle(self.path, ["AAA"], now.replace(hour=9))
        packet = fixture(0)
        packet.update(mode="offline",depth_unit="lots",main_cycle=data)
        self.assertEqual(check_support(packet,packet["assets"]), "unbound_tariff")
        from .sessions import digest
        packet["tariff"]["hash"] = digest({k:v for k,v in packet["tariff"].items() if k != "verified"})
        self.assertEqual(check_support(packet,packet["assets"]), "unbound_evidence")

    def test_outage_on_new_session(self):
        self.step(snapshot(17))
        before = self.step(snapshot(17,1))["models"]["control"]
        failed = snapshot(21)
        failed["api_ok"] = False
        result = self.step(failed)
        self.assertTrue(result["session"]["changed"])
        self.assertEqual(result["session"]["valued"], 1)
        self.assertIsNone(result["models"]["control"]["net_pnl_rub"])
        recovered = self.step(snapshot(21,1))
        self.assertEqual(recovered["session"]["valued"], 2)
        self.assertEqual(recovered["models"]["control"]["shares"], before["shares"])
        self.assertEqual(recovered["models"]["control"]["simulated_fills"], {})
