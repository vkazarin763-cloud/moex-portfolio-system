import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import public_refresh as u
sys.path.insert(0,str(Path("pinned/portfolio_engine/data").resolve()))
import issuer_disclosure_inventory as adapter

class Refresh(TestCase):
    def test_indexes(self):
        raw='<body>'+('финансовые результаты '*16)+'<a href="/report2026.pdf">Отчет 2026</a></body>'
        now=u.datetime.now(u.w.MSK)
        with patch.object(adapter,"fetch",side_effect=lambda url,hosts:(url,raw.encode(),raw)) as get:
            data=u.collect(now,42,adapter,dict.fromkeys(u.TARGETS,"2025-12-31"),lambda:u.datetime.now(u.w.MSK))
            self.assertEqual(get.call_count,5)
            self.assertEqual(u.check(data,now,42,u.datetime.now(u.w.MSK))["links"],5)
            data["rows"].pop()
            with self.assertRaises(ValueError):
                u.check(data,now,42,now)

    def test_timeout(self):
        now=u.datetime.now(u.w.MSK)
        with patch.object(adapter,"fetch",side_effect=AssertionError):
            with self.assertRaises(ValueError):
                u.collect(now,42,adapter,{},lambda:now+10*u.MIN)

    def test_needed(self):
        for hour,minute in ((11,10),(16,0)):
            now=u.datetime(2027,1,7,hour,minute,tzinfo=u.w.MSK)
            row=dict(id=9,created_at=now.isoformat(),run_attempt=1,event="workflow_dispatch")
            with patch.object(u.w,"api",return_value=dict(total_count=1,workflow_runs=[row])),patch.object(u.p,"verified") as check:
                for error in ("latest","partial","digest","changed during download"):
                    check.side_effect=ValueError(error)
                    self.assertEqual(u.needed(now,9),"producer_untrusted_or_active")
                check.side_effect=ValueError("expired run")
                self.assertEqual(u.needed(now,9),"scan")
                self.assertEqual(u.needed(now,10),"duplicate_or_unknown")
                self.assertEqual(u.needed(now+3*u.MIN,9),"outside_refresh")
                self.assertEqual(u.needed(now.replace(day=2),9),"outside_refresh")
                check.side_effect=None
                check.return_value=(now,{},None,None,{})
                cutoff=now.replace(hour=hour-5,minute=10)
                with patch.object(u.p,"oldest",return_value=cutoff),patch.object(u,"clocks",return_value=[cutoff]) as timestamps:
                    self.assertEqual(u.needed(now,9),"covered")
                    timestamps.return_value=[cutoff-u.timedelta(seconds=1)]
                    self.assertEqual(u.needed(now,9),"scan")

    def test_no_news(self):
        with self.assertRaises(ValueError):
            u.check(dict(schema="public-index/1",pin=u.PIN,run=1,attempt=1,news="complete",verified_reports=0),None,1,None)

    def test_receipt(self):
        import json,zipfile,io,os
        now=u.datetime(2027,1,4,11,30,tzinfo=u.w.MSK)
        start=now-20*u.MIN
        at=start.isoformat()
        data=dict(schema="public-index/1",pin=u.PIN,run=7,attempt=1,news="unavailable",verified_reports=0,
                  finished=at,rows=[dict(ticker=t,observed_at=at,html_sha256="a"*64,links=2) for t in u.TARGETS])
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w") as z:
            z.writestr("indexes.json",json.dumps(data))
        raw=buf.getvalue()
        pair=(dict(id=7,created_at=at),dict(id=8,created_at=at,digest="sha256:"+u.p.sha256(raw).hexdigest(),size_in_bytes=len(raw)))
        with patch.object(u,"datetime",wraps=u.datetime) as dt,patch.object(u,"latest",return_value=pair) as latest,patch.object(u.p,"github",return_value=raw) as get:
            dt.now.return_value=now
            self.assertEqual(u.receive(now)["news"],"unavailable")
            with self.assertRaises(ValueError):
                u.receive(now+300*u.MIN)
            latest.side_effect=[pair,None]
            with self.assertRaises(ValueError):
                u.receive(now)
            latest.side_effect=None
            get.return_value=raw[:-1]+b"X"
            with self.assertRaises(ValueError):
                u.receive(now)

    def test_original_clock(self):
        now=u.datetime(2027,1,4,16,30,tzinfo=u.w.MSK)
        at=now.isoformat()
        old=now-321*u.MIN
        rows=[dict(ticker=t,status="index_observed",verified_new_report=False,observed_at=at) for t in u.TARGETS]
        rows[0]["observed_at"]=old.isoformat()
        packet=dict(observed_at=at,sources=dict(listing=dict(observed_at=at),macro=dict(observed_at=at),
                   news=dict(end=at),disclosures=dict(rows=rows)))
        self.assertEqual(u.p.oldest(dict(created_at=at),packet),old)
        rows[0]["observed_at"]=(now+u.MIN).isoformat()
        with self.assertRaises(ValueError):
            u.p.oldest(dict(created_at=at),packet)
