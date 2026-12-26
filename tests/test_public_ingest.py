import unittest
from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch

from portfolio_engine.fundamentals import public_ingest as p


class Public(unittest.TestCase):
    def setUp(self):
        self.record = p.frozen()
        self.rows = list(self.record["sources"].values())

    def test_replay(self):
        self.assertEqual(p.snapshot(self.rows[::-1], self.record["asof"]), self.record)
        self.assertEqual(p.digest(self.record), p.PIN)
        self.assertEqual(p.report(self.rows)["validated"], 4)

    def test_duplicate_and_missing(self):
        for rows in (self.rows[:2], self.rows+self.rows[:1]):
            with self.assertRaises(ValueError):
                p.snapshot(rows, self.record["asof"])

    def test_lookahead(self):
        for hours in (-7, 1):
            rows = deepcopy(self.rows)
            rows[0]["retrieved"] = (p.parse_clock(self.record["asof"])+timedelta(hours=hours)).isoformat()
            with self.assertRaises(ValueError):
                p.snapshot(rows, self.record["asof"])

    def test_source(self):
        for url in ("http://www.novatek.ru", "https://www.novatek.ru.evil.example/",
                    p.URLS["n1"]+"&extra=1", "file:///etc/hosts"):
            with self.assertRaises(ValueError):
                p.download(url)
        self.assertIsNone(p.NoRedirect().redirect_request(None))
        with patch.object(p, "download", side_effect=TimeoutError):
            self.assertEqual(p.inspect("n9")["status"], "unavailable")
        with patch.object(p, "download", return_value=b"<html>captcha</html>"):
            self.assertEqual(p.inspect("n9")["status"], "parse_failed")

    def test_revision(self):
        for k, value in [("unit", "tonnes"), ("production", "515"), ("scope", "parent"),
                         ("period", "FY2026")]:
            rows = deepcopy(self.rows)
            row = next(r for r in rows if r["key"] == "n9")
            row["facts"][k] = value
            self.assertEqual(p.report(rows)["changes"]["n9"], "facts_changed")
            with self.assertRaises(ValueError):
                p.snapshot(rows, self.record["asof"])

    def test_html(self):
        text = ("новатэк предварительные производственные показатели 20 января 2026 "
                "в 2025 году добыча углеводородов составила 673 "+p.BOE+" "+p.TABLE+" "
                +p.LABEL+" 673 667 0,9%")
        self.assertEqual(p.parse("fy", text, self.record["asof"])["production"], "673")
        for bad in ("млн", "2025", "совместных", "673"):
            with self.assertRaises(ValueError):
                p.parse("fy", text.replace(bad, "changed"), self.record["asof"])
        with self.assertRaises(ValueError):
            p.parse("fy", text, "2026-01-01T00:00:00Z")

    def test_discovery(self):
        raw = '<a href="?id_4=9876">Предварительные производственные показатели</a>'
        self.assertEqual(p.discover(raw.encode()), ["9876"])

    def test_model(self):
        self.assertEqual(p.D(self.record["FY2026_nowcast"]["seasonal"]), p.D("689.3"))
        self.assertEqual(p.D(self.record["Q1_2027_forecast"]["base"]), p.D("180.4651"))
        for key in ("FY2026_nowcast", "Q1_2027_forecast"):
            f = self.record[key]
            self.assertLess(p.D(f["stress"]), p.D(f["seasonal"]))
            self.assertLess(p.D(f["base"]), p.D(f["high"]))

    def test_post_event(self):
        html = ("новатэк предварительные производственные показатели за 12 месяцев 2026 года "
                "москва, 20 января 2027 года "+p.TABLE+" "+p.LABEL+" 695,0 673 3,3%").encode()
        actual = dict(target="FY2026_nowcast", vintage=p.PIN, first_release=True,
                      published="2027-01-20T16:00:00Z", observed="2027-01-20T16:30:00Z",
                      url="https://www.novatek.ru/ru/investors/events/?id_4=99999",
                      sha256=p.hashlib.sha256(html).hexdigest(), release_id="99999",
                      unit=p.UNIT, scope=p.SCOPE)
        now = p.parse_clock(actual["observed"])
        result = p.score(actual, html, now)
        self.assertEqual(p.D(result["base_error"]), p.D("0.0717"))
        self.assertEqual(p.D(result["seasonal_error"]), p.D("5.7"))
        for k, value in [("unit", "bcm"), ("scope", "solo"), ("first_release", False),
                         ("target", "Q1_2027_forecast"), ("observed", "2028-01-01T00:00:00Z")]:
            with self.assertRaises(ValueError):
                p.score(dict(actual, **{k: value}), html, now)
        with self.assertRaises(ValueError):
            p.score(actual, html+b"x", now)
        revised = html.replace(b"673", b"670")
        with self.assertRaises(ValueError):
            p.score(dict(actual, sha256=p.hashlib.sha256(revised).hexdigest()), revised, now)
