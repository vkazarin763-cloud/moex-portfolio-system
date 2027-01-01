import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import route as r


class Router(TestCase):
    def test_four(self):
        for hour,name in [(7,"morning"),(11,"research"),(16,"research"),(21,"evening")]:
            now=r.datetime(2027,1,4,hour,30,tzinfo=r.MSK)
            self.assertEqual(r.route(now,"external-v1","workflow_dispatch",""),name)
            self.assertEqual(r.route(now,"external-v1","schedule","21 14 * * 1-5"),"inactive_trigger")
            self.assertEqual(r.route(now,"reserve-v1","workflow_dispatch",""),"inactive_trigger")
            self.assertEqual(r.route(now.replace(day=3),"external-v1","workflow_dispatch",""),"calendar_skip")
        self.assertEqual(r.route(now.replace(hour=17),"reserve-v1","schedule","21 14 * * 1-5"),"evening")

    def test_duplicate(self):
        with TemporaryDirectory() as root,patch.object(r,"restore",return_value=dict(observed_at="2027-01-01T00:00:00Z")),patch.object(r,"render",return_value="TEST"),patch.object(r,"output"),patch.object(r,"reserve",side_effect=[True,False]),patch.object(r.notify,"send",return_value="ambiguous") as send:
            env=dict(GITHUB_JOB="evening",GITHUB_REPOSITORY=r.REPO,GITHUB_REF="refs/heads/main",
                     GITHUB_RUN_ID="1",GITHUB_RUN_ATTEMPT="1",ROUTER="external-v1",RUNNER_TEMP=root,
                     GITHUB_EVENT_NAME="workflow_dispatch",TELEGRAM_CHAT_ID="test",TELEGRAM_BOT_TOKEN="test")
            clock=lambda:r.datetime(2027,1,4,21,30,tzinfo=r.MSK)
            self.assertEqual(r.run("claim",env,clock),0)
            self.assertEqual(r.run("deliver",env,clock),1)
            with self.assertRaises(ValueError):
                r.run("claim",dict(env,GITHUB_RUN_ID="2"),clock)
            with self.assertRaises(ValueError):
                r.run("claim",dict(env,GITHUB_RUN_ATTEMPT="2"),clock)
            send.assert_called_once()
            self.assertFalse(list(Path(root).iterdir()))

    def test_changed(self):
        with patch.object(r.source,"resolve",return_value=999),patch.object(r.d,"read",side_effect=AssertionError):
            with self.assertRaises(ValueError):
                r.restore()

    def test_disabled(self):
        with patch.object(r,"restore",side_effect=AssertionError):
            self.assertEqual(r.run("slot",{},lambda:r.datetime(2027,1,4,11,30,tzinfo=r.MSK)),0)

    def test_create_only(self):
        with patch.object(r.subprocess,"check_output",return_value=b'{"content":{"path":"summary/2027-01-04.txt","type":"file"}}') as request:
            self.assertTrue(r.reserve("2027-01-04"))
            payload=r.json.loads(request.call_args.kwargs["input"])
            self.assertNotIn("sha",payload)
            self.assertEqual(payload["branch"],"state/portfolio-evening-v1")
            self.assertNotIn("main",request.call_args.args[0])

    def test_open_entry(self):
        from contextlib import redirect_stdout
        from io import StringIO
        clock=lambda:r.datetime(2027,1,4,16,30,tzinfo=r.MSK)
        env=dict(GITHUB_EVENT_NAME="workflow_dispatch",ROUTER="external-v1",GITHUB_RUN_ID="2")
        with patch.object(r,"restore",return_value=dict(book=dict(positions={}),observed_at="2027-01-01T00:00:00Z")),patch.object(r.d,"evidence",return_value={}),patch.object(r.d,"unique",return_value=True),patch.object(r.d.p,"verified",side_effect=ValueError("latest")),patch.object(r,"reserve",side_effect=AssertionError),patch.object(r.notify,"send",side_effect=AssertionError),redirect_stdout(StringIO()) as out:
            self.assertEqual(r.run("slot",env,clock),0)
            self.assertEqual(r.json.loads(out.getvalue())["status"],"latest")

    def test_claim_timeout(self):
        with patch.object(r.subprocess,"check_output",side_effect=TimeoutError) as request:
            with self.assertRaises(TimeoutError):
                r.reserve("2027-01-04")
            request.assert_called_once()

    def test_late_reserve_and_exclusion(self):
        at=r.datetime(2027,1,4,19,43,tzinfo=r.MSK)
        self.assertEqual(r.route(at,"reserve-v1","schedule","21 14 * * 1-5"),"evening")
        self.assertEqual(r.route(at,"reserve-v1","schedule","21 8,11 * * 1-5"),"inactive_trigger")
        self.assertEqual(r.route(at,"external-v1","schedule","21 14 * * 1-5"),"inactive_trigger")
        self.assertEqual(r.route(at.replace(hour=22),"reserve-v1","schedule","21 14 * * 1-5"),"off_slot")
        self.assertEqual(r.route(at,"","schedule","21 14 * * 1-5"),"inactive_trigger")
