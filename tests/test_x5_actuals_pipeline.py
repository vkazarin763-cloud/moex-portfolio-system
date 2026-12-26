import tempfile
import unittest
from pathlib import Path
from hashlib import sha256
from portfolio_engine.fundamentals import x5_actuals_pipeline as p


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.r,self.c,self.d=p.fixture_packet()
        self.now=p.parse_clock(self.r["observed"])

    def valid(self,r=None,c=None,d=None,fixture=True):
        return p.reviewed_actual(r or self.r,c or self.c,d or self.d,self.now,fixture)

    def test_find_validate_save_score(self):
        with tempfile.TemporaryDirectory() as root:
            journal=Path(root)
            result=p.save_score(self.r,self.c,self.d,journal,self.now,True)
            self.assertTrue(result["synthetic"])
            self.assertFalse(result["trading"])
            self.assertEqual(result["scorecard"]["scored"],1)
            self.assertEqual(result["x5"]["score"]["naive_errors"]["seasonal"],"70513")
            self.assertTrue((journal/"x5"/"first.json").exists())
            with self.assertRaises(ValueError):
                p.save_score(self.r,self.c,self.d,journal,self.now,True)

    def test_no_fixture_in_live(self):
        with self.assertRaises(ValueError):
            self.valid(fixture=False)
        with self.assertRaises(ValueError):
            self.valid(dict(self.r,synthetic=False),fixture=False)

    def test_bad_origin(self):
        for url in ("http://x5.ru/ru/news/foo","https://x5.ru.evil/ru/news/foo",
                    "https://x5.ru/ru/news/../foo","https://x5.ru/ru/news/foo?x=y"):
            with self.assertRaises(ValueError):
                p.allowed(url)

    def test_missing_listing(self):
        c=b'<a href="https://elsewhere.ru/ru/news/fy-2026-results">2026 results</a>'
        with self.assertRaises(ValueError):
            self.valid(dict(self.r,calendar_sha256=sha256(c).hexdigest()),c=c)

    def test_review_and_hash(self):
        for k,v in (("revision",1),("first_release_reviewed",False),("same_basis_reviewed",False),
                    ("source_sha256","wrong"),("published","2027-03-22T12:00:00Z")):
            with self.assertRaises(ValueError):
                self.valid(dict(self.r,**{k:v}))

    def test_false_row(self):
        for row in ("Net retail sales 5 100 000 4 642 034","Revenue 5 100 000 4 642 035",
                    "Revenue 4 642 034 5 100 000","Revenue 5 100 000 4 642 034 9"):
            d=self.d.replace(self.r["revenue_line"].encode(),row.encode())
            with self.assertRaises(ValueError):
                self.valid(dict(self.r,revenue_line=row,source_sha256=sha256(d).hexdigest()),d=d)

    def test_ambiguous_line(self):
        d=self.d+b'<p>Revenue 5 100 000 4 642 034</p>'
        with self.assertRaises(ValueError):
            self.valid(dict(self.r,source_sha256=sha256(d).hexdigest()),d=d)

    def test_wrong_unit_scope_period(self):
        for k,bad in (("unit_line","USD million"),("scope_line","retail group"),("columns_line","FY 2025 FY 2026")):
            d=self.d.replace(self.r[k].encode(),bad.encode())
            with self.assertRaises(ValueError):
                self.valid(dict(self.r,**{k:bad,"source_sha256":sha256(d).hexdigest()}),d=d)

    def test_earlier_date(self):
        d=self.d.replace(b"2027-03-21",b"2026-12-31")
        with self.assertRaises(ValueError):
            self.valid(dict(self.r,date_line="2026-12-31",published="2026-12-31T12:00:00Z",
                           source_sha256=sha256(d).hexdigest()),d=d)
