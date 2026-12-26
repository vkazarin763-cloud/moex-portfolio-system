import json
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock

from portfolio_engine.data.moex_iss import MoexISSError
from .__main__ import run
from .cycle import cycle
from .demo import fixture


from .sessions import MSK, digest


def open_calendar():
    from datetime import datetime
    day = datetime.now(MSK).date().isoformat()
    return dict(source="fixture", days={day:[day+"T00:00:00+03:00", day+"T23:59:59.999999+03:00"]})


class Multi(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.db = Path(d.name)/"book"

    def read(self, s):
        return run(json.dumps(s).encode(), self.db)

    def test_partial_restart_and_cash(self):
        first = self.read(fixture(0))
        self.assertEqual(first["models"]["control"]["targets"]["AAA"], 90)
        step = fixture(1)
        r = self.read(step)
        self.assertEqual(r, self.read(step))
        row = r["models"]["control"]
        self.assertEqual(row["simulated_fills"]["AAA"], dict(shares=20, unfilled=70, fee_kop=81))
        self.assertEqual(row["shares"]["BBB"], 90)
        self.assertEqual(row["cash_rub"], 79971.97)
        self.assertEqual(row["net_pnl_rub"], -44.03)
        self.assertEqual(r["models"]["defensive"]["shares"]["BBB"], 40)
        self.assertIsNone(r["models"]["v2"]["net_pnl_rub"])
        final = self.read(fixture(2))["models"]
        self.assertEqual(final["adaptive"]["cash_rub"], 99955.97)
        self.assertEqual(final["control"]["shares"]["AAA"], 40)
        with sqlite3.connect(self.db) as c:
            self.assertEqual(c.execute("select count(*) from events").fetchone()[0], 3)
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("delete from events")

    def test_rank_and_overspend(self):
        names = [f"S{i:02}" for i in range(25)]
        first = fixture(0, names)
        second = fixture(1, names)
        for s in (first, second):
            s["tariff"]["buy_bps"] = 100
            for a in s["assets"].values():
                a["quote"].update(depth_lots=100000, lot=1)
        r = self.read(first)
        self.assertEqual(list(r["ranked_weights"]), names[:10])
        self.assertEqual(r["rejected"]["S10"], "name_limit")
        for a in second["assets"].values():
            a["quote"].update(bid=10900, ask=10910)
        row = self.read(second)["models"]["control"]
        self.assertGreater(row["cash_rub"], 4900)
        self.assertTrue(any(f["unfilled"] for f in row["simulated_fills"].values()))

    def test_invalid_one_blocks_all_and_cancels(self):
        self.read(fixture(0))
        for i, reason in enumerate(("missing_quote","stale_or_future_quote",
                                     "report_unverified_or_revised","api_failure","unverified_tariff"),1):
            s = fixture(i)
            a = s["assets"]["BBB"]
            if i == 1:
                del a["quote"]
            elif i == 2:
                a["quote"]["at"] = "2025-01-15T09:00:00Z"
            elif i == 3:
                a["evidence"]["report"]["status"] = "revised"
            elif i == 4:
                s["api_ok"] = False
            else:
                s["tariff"]["verified"] = False
            self.assertEqual(self.read(s)["models"]["control"]["reason"], reason)
        self.assertEqual(self.read(fixture(6))["models"]["control"]["simulated_fills"], {})

    def test_synchronous_history_and_short(self):
        for i in range(2):
            s = fixture(i)
            s["assets"]["CCC"]["assessment"]["direction"] = "SHORT"
            for k in ("AAA","BBB"):
                closes = {(date(2024,12,15)+timedelta(days=j)).isoformat()+"T12:00:00Z":1000+j*j
                          for j in range(31-(i==0 and k=="BBB"))}
                s["assets"][k]["history"] = dict(source="fixture", unit=s["unit"],
                                                   received=s["as_of"], closes=closes)
            r = self.read(s)
            self.assertIn("short_disabled", r["rejected"]["CCC"])
            if not i:
                self.assertIsNone(r["correlation"])
            else:
                self.assertAlmostEqual(r["correlation"]["AAA-BBB"], 1)
                self.assertEqual(r["rejected"]["BBB"], "correlation_limit")

    def test_outage(self):
        client = Mock()
        client._get.side_effect = MoexISSError("failure")
        r = cycle(client, ["AAA","BBB"], self.db, calendar=open_calendar())
        client._get.assert_called_once()
        self.assertEqual(r["missing_quotes"], ["AAA","BBB"])
        self.assertEqual(r["models"]["control"]["reason"], "api_failure")

    def test_batch_snapshot(self):
        from datetime import datetime, timezone
        client = Mock()
        now = datetime.now(timezone.utc)
        t = now.isoformat()
        def block(cols, rows):
            return dict(columns=cols.split(), data=rows)
        symbols = ["AAA","BBB"]
        client._get.return_value = dict(
            securities=block("SECID BOARDID LOTSIZE CURRENCYID", [[k,"TQBR",10,"SUR"] for k in symbols]),
            marketdata=block("SECID BOARDID BID OFFER BIDDEPTH OFFERDEPTH SYSTIME UPDATETIME TRADINGSTATUS",
                [[k,"TQBR",100,100.1,8,5,t,t[11:],"T"] for k in symbols]))
        packet = fixture(0, symbols)
        packet.update(mode="offline", prepared_at=t, depth_unit="lots")
        packet["tariff"].update(source="test-only", at=t, expires=(now+timedelta(minutes=5)).isoformat())
        packet["tariff"]["hash"] = digest({k:v for k,v in packet["tariff"].items() if k != "verified"})
        for k,a in packet["assets"].items():
            a["assessment"]["symbol"] = k
            for kind, e in a["evidence"].items():
                content = dict(symbol=k, value=a.get(kind, packet.get(kind, "test")))
                e.update(content=content, hash=digest(content))
                e.update(source="test-only", received=t, published=t)
        r = cycle(client, symbols, self.db, packet, open_calendar())
        self.assertEqual(r["models"]["control"]["status"], "planned", r)
        self.assertEqual(r["models"]["control"]["targets"], {"AAA":90,"BBB":90})
        client._get.assert_called_once()
        with sqlite3.connect(self.db) as c:
            raw = json.loads(c.execute("select raw from events").fetchone()[0])
        self.assertEqual(raw["assets"]["AAA"]["quote"]["depth_lots"], 5)
