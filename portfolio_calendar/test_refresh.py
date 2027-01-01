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
