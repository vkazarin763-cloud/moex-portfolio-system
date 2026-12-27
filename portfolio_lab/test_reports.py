from hashlib import sha256
from io import BytesIO
import json
import sqlite3
import unittest
from unittest.mock import Mock,patch
from zipfile import ZipFile

from . import acquire,reports


class Reports(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        acquire.setup(self.db)
        self.http = self.enterContext(patch("requests.Session.get"))
        self.response = self.http.return_value.__enter__.return_value
        self.response.status_code = 200
        self.response.headers = {}
        self.body = b"%PDF-test"
        self.response.iter_content.return_value = [self.body]
        self.url = "https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1"
        self.meta = dict(kind="archive",pdf=sha256(self.body).hexdigest())
        self.rows = {k:dict(priority="complete_ttm",issuer="private",isin="private") for k in ("ONE","TWO")}
        self.routes = {k:{self.url+k:self.meta} for k in self.rows}
        self.enterContext(patch.object(reports,"card_adapter"))
        self.enterContext(patch.object(reports,"registry",return_value=self.routes))

    def batch(self):
        return reports.run(acquire.Public(self.db),Mock(),dict(rows=self.rows,queue=list(self.rows)),"pin")

    def test_repeat_and_privacy(self):
        first = self.batch()
        self.assertEqual(first["matched_pdf"],2)
        self.assertEqual(first["latest_verified"],0)
        self.assertNotIn("private",json.dumps(first))
        second = self.batch()
        self.assertEqual(second["calls"],0)
        self.assertEqual(first["packet_sha256"],second["packet_sha256"])
        self.assertEqual(self.db.execute("select count(*) from blobs").fetchone()[0],1)
        self.assertEqual(self.db.execute("select count(*) from report_batches").fetchone()[0],1)

    def test_persistent_denial_family(self):
        self.response.status_code = 403
        self.routes["TWO"] = {self.url.replace("www.",""):self.meta}
        first = self.batch()
        self.assertEqual(first["calls"],1)
        self.assertEqual(first["host_blocked"],2)
        self.assertEqual(self.batch()["calls"],0)
        last,blocked,turn = reports.state(self.db)
        self.assertEqual(next(reports.plans(list(self.rows),self.routes,last,blocked,turn,"9999"))[0],"TWO")

    def test_revision(self):
        self.response.iter_content.return_value = [b"%PDF-different"]
        r = self.batch()
        self.assertEqual(r["batch"]["changed_pdf_review"],2)
        self.assertEqual(r["matched_pdf"],0)

    def test_limit(self):
        self.rows = {str(i):self.rows["ONE"] for i in range(15)}
        self.routes.clear()
        self.routes.update({k:{self.url+k:self.meta} for k in self.rows})
        self.assertEqual(self.batch()["calls"],12)
        self.assertEqual(self.batch()["calls"],3)

    def test_candidate_scope(self):
        index = "https://polyus.com/results/"
        links = [dict(url=u,year_tokens=["2026"]) for u in (
            "https://polyus.com/ok.pdf","https://evil.invalid/a.pdf","https://polyus.com/a.pdf?q=x",
            "http://polyus.com/1.pdf","https://www.unipro.energy/files/15/")]
        routes = {"ONE":{index:dict(kind="index")}}
        reports.candidates(routes,{("ONE",index):("",None,dict(links=links))})
        self.assertEqual(set(routes["ONE"]),{index,"https://polyus.com/ok.pdf"})

    def test_zip_hash_and_path(self):
        for name,ok in [("doc.pdf",True),("../doc.pdf",False),("doc.xlsx",False)]:
            body = BytesIO()
            with ZipFile(body,"w") as z:
                z.writestr(name,self.body)
            self.assertEqual(reports.pdf_match(body.getvalue(),self.meta["pdf"]),ok)
            self.assertFalse(reports.pdf_match(body.getvalue(),"0"*64))

    def test_exact_endpoint(self):
        client = acquire.Public(self.db)
        client.report_urls = {"https://polyus.com/example/"}
        with self.assertRaises(ValueError):
            client.get("https://polyus.com/unreviewed")
        self.http.assert_not_called()

    def test_503_deferred(self):
        self.response.status_code = 503
        self.assertEqual(self.batch()["calls"],1)
        self.assertEqual(self.batch()["calls"],0)
        at,due = self.db.execute("SELECT at,due FROM report_history").fetchone()
        dt = reports.datetime.fromisoformat
        self.assertEqual(dt(due)-dt(at),reports.timedelta(hours=12))

    def test_index_change_not_promotion(self):
        client = acquire.Public(self.db)
        inv = Mock(SOURCES={})
        inv.scan.return_value = dict(status="index_observed",candidates=[dict(url="new")])
        self.response.iter_content.return_value = [b"<html>test</html>"]
        prior = ("","old",dict(links=[dict(url="original")]))
        outcome,r = reports.check(client,inv,"ONE","https://polyus.com/index",dict(kind="index"),prior,None)
        self.assertEqual(outcome,"index_observed")
        self.assertEqual(r["added"],1)
        self.assertTrue(r["changed"])
        self.assertFalse(r["latest_confirmed"])
        self.assertIsNone(r["published_at"])
