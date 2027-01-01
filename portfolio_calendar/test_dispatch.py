from unittest import TestCase
from unittest.mock import patch
import io
import os
import json
import dispatch as d

p,w=d.p,d.w


class Dispatch(TestCase):
    def setUp(self):
        self.now=p.stamp("2027-01-07T11:30:00+03:00")
        self.r=dict(id=5,run_attempt=1,head_branch="main",head_repository=dict(full_name=w.REPO),
                    event="workflow_dispatch",path=".github/workflows/portfolio-readiness.yml")
        self.rows=self.enterContext(patch.object(d,"triggers"))
        self.dt=self.enterContext(patch.object(d,"datetime"))
        self.check=self.enterContext(patch.object(p,"verified"))
        self.enterContext(patch.dict(os.environ,{"GITHUB_RUN_ID":"5"},clear=True))

    def run_at(self,now,duplicate=False):
        self.dt.now.return_value=now
        self.rows.return_value=[dict(self.r,created_at=now.isoformat())]*(2 if duplicate else 1)
        with patch("sys.stdout",new_callable=io.StringIO) as out:
            d.main()
            result=json.loads(out.getvalue())
            self.assertEqual(result["ai_calls"],0)
            return result

    def test_local_summary_duplicate(self):
        with patch.object(p,"reference",return_value=({},{"x":[]})):
            self.assertEqual(self.run_at(self.now.replace(hour=7))["issuer_groups"],1)
        evening=self.now.replace(hour=21)
        self.assertEqual(self.run_at(evening)["fresh_ledger"],"unavailable")
        self.assertEqual(self.run_at(evening,True)["status"],"duplicate_or_untrusted")
        self.assertEqual(self.run_at(self.now,True)["status"],"duplicate_or_untrusted")
        self.r["run_attempt"]=2
        self.assertEqual(self.run_at(self.now)["status"],"duplicate_or_untrusted")
        self.check.assert_not_called()

    def test_off(self):
        for now in (self.now.replace(day=1),self.now.replace(day=11),
                    self.now.replace(minute=36),self.now.replace(minute=21)):
            self.run_at(now)
        self.check.assert_not_called()
        self.rows.assert_not_called()

    def test_refresh(self):
        for h,m in ((11,10),(16,0)):
            target=self.now.replace(hour=h)
            now=target.replace(minute=m)
            self.check.side_effect=ValueError("expired run")
            self.assertEqual(self.run_at(now)["status"],"quota_unknown")
            q=dict(complete_budget_verified=True,known_at=now.isoformat(),
                   expires_at=target.isoformat(),slot=target.isoformat())
            self.assertEqual(d.dispatch(now,5,q)["status"],"refresh_required_dry_run")
            q["known_at"]=(now-2*d.MIN).isoformat()
            self.assertEqual(d.dispatch(now,5,q)["status"],"quota_unknown")
            for reason in ("partial","latest","artifact count","changed during download"):
                self.check.side_effect=ValueError(reason)
                self.assertEqual(self.run_at(now)["status"],"source_unavailable")

    def test_exact_clock(self):
        for h in (11,16):
            now=self.now.replace(hour=h)
            earliest=(now-320*d.MIN)
            stamp=earliest.isoformat()
            data=dict(observed_at=stamp,sources=dict(news=dict(end=stamp),
                      listing=dict(observed_at=stamp),macro=dict(observed_at=stamp)),rows=[{}])
            self.check.return_value=(now,dict(id=7,run_attempt=1,created_at=stamp),
                                     dict(id=8,digest="sha256:"+"a"*64),None,data)
            self.assertEqual(self.run_at(now)["status"],"limited_research")
            data["sources"]["news"]["end"]=(earliest-d.timedelta(seconds=1)).isoformat()
            self.assertEqual(self.run_at(now)["status"],"expires_before_end")
            self.assertEqual(self.run_at(now-d.timedelta(seconds=1))["status"],"off_slot")
