from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock
import json
import os

from portfolio_engine.fundamentals import synthesis_budget as b
from portfolio_engine.fundamentals import issuer_analyst_research as ai
from portfolio_engine.fundamentals import multi_agent_research as critic


def validate(obj,batch):
    if obj!={"ok":True}:
        raise ValueError("reject")
    return obj


class Transport(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))/"quota"
        b.initialize(self.root)
        self.start=int(datetime.fromisoformat("2027-01-04T07:30:00+03:00").timestamp())
        self.now=self.start
        self.enterContext(patch.object(b.time,"time",side_effect=lambda:self.now))
        self.enterContext(patch.dict(os.environ,dict(GITHUB_ACTIONS="",GROQ_API_KEY="offline",GROQ_MODEL="test",
            PORTFOLIO_BUDGET_ROOT=str(self.root),PORTFOLIO_USAGE_FILE="",
            PORTFOLIO_EVIDENCE_SHA256="b"*64)))
        self.window()
        self.slot(0)
        self.post=self.enterContext(patch.object(ai.requests,"post"))
        self.result=dict(model="test",choices=[dict(finish_reason="stop",message=dict(content='{"ok":true}'))],
                         usage=dict(prompt_tokens=80,completion_tokens=20,total_tokens=100))
        self.post.return_value=Mock(status_code=200,headers={})
        self.post.return_value.json.return_value=self.result

    def window(self,offset=0,**limits):
        start=self.start+offset
        c=dict(start=start,known=start,stop=start+86400,provider="groq",model="test",
               receipt="a"*64,billing="free_only",calls=100,tokens=200000,rpm=100,tpm=50000)
        c.update(limits)
        path=self.root/"policy.json"
        path.write_text(json.dumps(c))
        path.chmod(0o600)
        os.environ["PORTFOLIO_POLICY_SHA256"]=b.sha256(path.read_bytes()).hexdigest()

    def slot(self,offset):
        self.now=self.start+offset
        os.environ.update(PORTFOLIO_SLOT=b.slot_key(self.now),PORTFOLIO_CYCLE=str(offset),
                          PORTFOLIO_EVIDENCE_AT=str(self.now),PORTFOLIO_EVIDENCE_UNTIL=str(self.now+300))

    def send(self,i=0):
        return ai.call([{"evidence":i}],"groq",system="test",validator=validate)

    def blocked(self,i=0):
        with self.assertRaises(ai.ProviderFailure):
            self.send(i)

    def test_cache(self):
        self.assertEqual(self.send(),self.send())
        self.assertEqual(self.post.call_count,1)
        self.now+=181
        self.blocked()
        os.environ["PORTFOLIO_EVIDENCE_SHA256"]="c"*64
        self.send()
        self.assertEqual(self.post.call_count,2)

    def test_no_fallback(self):
        with self.assertRaises(ai.ProviderFailure):
            ai.call([],"gigachat")
        self.assertEqual(critic.critic([])[0],[])
        self.post.assert_not_called()

    def test_lost(self):
        self.post.side_effect=TimeoutError()
        with self.assertRaises(TimeoutError):
            self.send()
        self.blocked()
        with b.database(self.root) as db:
            self.assertEqual(db.execute("SELECT charged=reserved FROM attempts").fetchall(),[(1,)])
        self.assertEqual(self.post.call_count,1)

    def test_unknown(self):
        self.result["usage"]["total_tokens"]=True
        self.blocked()
        self.blocked()
        self.assertEqual(self.post.call_count,1)

    def test_invalid(self):
        self.result["choices"][0]["message"]["content"]="{}"
        self.blocked()
        self.blocked()
        self.assertEqual(self.post.call_count,1)

    def test_429(self):
        self.post.return_value.status_code=429
        self.post.return_value.json.return_value={"error":{"message":"requests per day"}}
        with self.assertRaises(ai.ProviderRateLimit):
            self.send()
        self.blocked(2)
        self.assertEqual(self.post.call_count,1)

    def test_duplicate_owner(self):
        self.send()
        os.environ["PORTFOLIO_CYCLE"]="second-trigger"
        self.blocked(1)
        self.assertEqual(self.post.call_count,1)

    def test_concurrent(self):
        self.window(calls=1)
        def attempt(i):
            try:
                self.send(i)
                return 1
            except ai.ProviderFailure:
                return 0
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(attempt,[1,2])),1)
        self.assertEqual(self.post.call_count,1)

    def test_rolling_calls(self):
        for h in (0,4,9,14):
            self.slot(h*3600)
            for i in range(15):
                self.send(i)
            self.blocked(16)
        self.window(86400)
        self.slot(86400)
        self.blocked()
        self.now+=1
        self.send()
        self.assertEqual(self.post.call_count,61)

    def test_tokens(self):
        self.blocked("x"*38000)
        self.window(tpm=500)
        self.blocked()
        self.post.assert_not_called()

    def test_storage(self):
        os.environ["PORTFOLIO_BUDGET_ROOT"]+="-missing"
        self.blocked()
        self.post.assert_not_called()

    def test_overrun_latches(self):
        self.result["usage"]=dict(prompt_tokens=5000,completion_tokens=100,total_tokens=5100)
        self.blocked()
        self.blocked(1)
        with b.database(self.root) as db:
            self.assertEqual(db.execute("SELECT charged,outcome FROM attempts").fetchone(),(5100,"overrun"))
        self.assertEqual(self.post.call_count,1)

    def test_rolling_tokens(self):
        # Lost responses reserve the entire ceiling across four independent slots.
        self.post.side_effect=TimeoutError()
        for h in (0,4,9,14):
            self.slot(h*3600)
            with self.assertRaises(TimeoutError):
                self.send("x"*35000)
            self.blocked("different")
        self.window(86400)
        self.slot(86400)
        self.blocked("y"*6000)
        self.assertEqual(self.post.call_count,4)

    def test_policy_and_time(self):
        self.send()
        self.now-=1
        self.blocked(1)
        self.now+=302
        self.blocked(2)
        self.slot(4*3600)
        os.environ["PORTFOLIO_POLICY_SHA256"]="0"*64
        self.blocked(3)
        self.assertEqual(self.post.call_count,1)

    def test_prompt_cache_identity(self):
        self.send()
        ai.call([{"evidence":0}],"groq",system="updated",validator=validate)
        os.environ["GROQ_MODEL"]="different"
        self.blocked()
        self.assertEqual(self.post.call_count,2)

    def test_cap_minute(self):
        self.window(rpm=1)
        self.send()
        self.blocked(1)
        self.now+=61
        self.send(1)
        self.assertEqual(self.post.call_count,2)
