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
        with TemporaryDirectory() as root,patch.object(r,"restore",return_value={}),patch.object(r,"render",return_value="TEST"),patch.object(r,"output"),patch.object(r,"reserve",side_effect=[True,False]),patch.object(r.notify,"send",return_value="ambiguous") as send:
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
