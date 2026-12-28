from datetime import datetime,timedelta,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from io import BytesIO
import notify as n


class Alerts(unittest.TestCase):
    def setUp(self):
        self.t = datetime.now(timezone.utc).replace(microsecond=0)
        self.paper = dict(observed_at=self.t.isoformat(),persistent=True,research_only=True,
                          trading_enabled=False,status="indicative_paper_pilot",book=dict(fills=[],positions={}))
        self.j = dict(research_only=True,trading_enabled=False,closed_trades=[],open_positions=[],closed_net_pnl="0")
        for i in range(41):
            self.open("T"+str(i),1,-3600)
        self.rows = self.paper["book"]["fills"]
        prefix = n.digest(self.rows)
        self.enterContext(patch.object(n,"BASE",prefix))
        self.cursor = dict(count=41,prefix=prefix,run=89,attempt=1)
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cutoff = self.t-timedelta(minutes=30)
        self.enterContext(patch.dict(os.environ,{"TELEGRAM_BOT_TOKEN":"123:fixture","TELEGRAM_CHAT_ID":"-10"}))

    def fill(self,k,q,action,side,seconds,price):
        at = (self.t+timedelta(seconds=seconds)).isoformat()
        key = "|".join(("experimental-paper",at,k,"BUY" if q>0 else "SELL",str(abs(q))))
        f = dict(ticker=k,qty=q,fee="1",at=at,quote=at,price=price,indicative=True,
                 execution_allowed=False,action=action,direction=side,reason="test",
                 id=sha256(key.encode()).hexdigest(),borrow_cost="0")
        self.paper["book"]["fills"].append(f)
        return f

    def open(self,k,q,seconds=-5):
        side = "LONG" if q>0 else "SHORT"
        f = self.fill(k,q,"open",side,seconds,"100")
        self.paper["book"]["positions"][k] = dict(qty=q)
        self.j["open_positions"].append(dict(ticker=k,direction=side,qty=abs(q),entry_price="100",
                                               entry_reason="test",opened_at=f["at"]))
        return f

    def close(self,e):
        k,q = e["ticker"],e["qty"]
        f = self.fill(k,-q,"close",e["direction"],-1,"95")
        tax = int(q<0)
        f["borrow_cost"] = str(tax)
        net = -5*q-2-tax
        self.j["closed_net_pnl"] = str(int(self.j["closed_net_pnl"])+net)
        self.j["closed_trades"].append(dict(ticker=k,entry_id=e["id"],exit_id=f["id"],qty=abs(q),
            entry_price="100",exit_price="95",opened_at=e["at"],closed_at=f["at"],entry_reason="test",
            exit_reason="test",gross_pnl=str(-5*q),fees="2",borrow_cost=str(tax),net_pnl=str(net),
            return_pct=str(net/abs(q)),direction=e["direction"]))
        self.j["open_positions"] = [x for x in self.j["open_positions"] if x["ticker"]!=k]
        del self.paper["book"]["positions"][k]

    def delta(self,run=92,attempt=1):
        return n.delta(self.paper,self.j,self.cursor,run,attempt,self.cutoff,self.t)

    def test_dry_silent_and_catchup(self):
        self.assertEqual(self.delta(),([],None))
        self.open("OLD",1,-1850)
        long = self.open("ABC",10)
        short = self.open("DEF",-10)
        self.close(long)
        self.close(short)
        texts,self.cursor = self.delta()
        self.assertEqual(self.cursor["eligible"],4)
        self.assertNotIn("OLD",texts[0])
        for word in ("Открытие LONG","Закрытие SHORT","47 ₽","-52 ₽","заём 1"):
            self.assertIn(word,texts[0])
        for run,attempt in [(92,1),(92,2),(91,1),(93,1)]:
            self.assertEqual(self.delta(run,attempt),([],None))

    def test_duplicate_and_revision(self):
        e = self.open("ABC",10)
        self.rows.append(e)
        with self.assertRaises(ValueError):
            self.delta()
        self.rows.pop()
        _,self.cursor = self.delta()
        e["fee"] = "3"
        with self.assertRaises(ValueError):
            self.delta(93)

    def test_close_mismatch(self):
        self.close(self.open("BBB",-10))
        self.j["closed_trades"][0]["net_pnl"] = "999"
        with self.assertRaises(ValueError):
            self.delta()

    def test_chunking(self):
        for i in range(40):
            self.open(f"Z{i}",1)["reason"] = "д"*1000
            self.j["open_positions"][-1]["entry_reason"] = "д"*1000
        texts,_ = self.delta()
        self.assertGreater(len(texts),1)
        self.assertTrue(all(len(x.encode("utf-16-le"))<=7600 for x in texts))

    def test_empty_or_untrusted(self):
        self.paper["observed_at"] = (self.t-timedelta(minutes=45)).isoformat()
        self.open("X",1)
        with self.assertRaises(ValueError):
            self.delta()
        with self.assertRaises(ValueError):
            n.trusted(dict(action="completed",repository=dict(full_name="fork")),self.t)
        with self.assertRaises(ValueError):
            n.unpack(b"bad","0"*64)

    def test_claim_then_crash_or_timeout(self):
        self.open("NEW",10)
        remote = self.cursor
        def api(path,*args):
            if path.startswith(n.CURSOR):
                return dict(content=n.base64.b64encode(json.dumps(remote).encode()),sha="1"*40)
            return dict(path=".github/workflows/portfolio-paper-telegram.yml",state="active",
                        created_at=self.cutoff.isoformat())
        def commit(new,sha):
            remote.update(new)
            return "2"*40
        event = self.folder/"event"
        event.write_text("{}")
        with patch.dict(os.environ,GITHUB_EVENT_PATH=str(event),GITHUB_OUTPUT=str(self.folder/"output")), \
                patch.object(n,"api",side_effect=api),patch.object(n,"commit",side_effect=commit), \
                patch.object(n,"trusted",return_value=(self.paper,self.j,dict(run_number=92,run_attempt=1))), \
                patch.object(n,"HTTPSConnection",side_effect=TimeoutError("private")) as http:
            self.assertEqual(n.claim(self.folder)["status"],"claimed")
            self.assertEqual(remote["status"],"ambiguous")
            self.assertEqual(n.claim(self.folder)["status"],"silent")
            http.assert_not_called()
            n.deliver(self.folder)
            self.assertEqual(n.finalize(self.folder)["status"],"ambiguous")
            self.assertEqual(n.claim(self.folder)["status"],"silent")
            http.assert_called_once()

    def test_telegram(self):
        with patch.object(n,"HTTPSConnection") as http:
            r = http.return_value.getresponse.return_value.__enter__.return_value
            for code,ok,chat,expected in [(200,True,-10,"delivered"),(200,True,-11,"ambiguous"),
                                          (429,False,-10,"failed"),(302,False,-10,"ambiguous")]:
                r.status = code
                r.read.return_value = json.dumps(dict(ok=ok,result=dict(chat=dict(id=chat),message_id=1)))
                self.assertEqual(n.send("test","123:fixture","-10"),expected)
            self.assertEqual(http.call_args.args[0],"api.telegram.org")
            self.assertTrue(http.call_args.kwargs["context"].check_hostname)
            self.assertEqual(http.call_count,4)


    def test_artifact_binding(self):
        body = BytesIO()
        with ZipFile(body,"w") as z:
            for name,doc in zip(n.FILES,(self.paper,self.j)):
                z.writestr(name,json.dumps(doc))
        blob = body.getvalue()
        run = dict(id=50,run_number=90,run_attempt=2,workflow_id=461639256,name="Portfolio readiness",
                   head_branch="main",head_sha="a"*40,head_repository=dict(full_name=n.REPO),
                   repository=dict(full_name=n.REPO),status="completed",event="schedule",conclusion="success",
                   path=".github/workflows/portfolio-readiness.yml",updated_at=self.t.isoformat(),
                   run_started_at=(self.t-timedelta(minutes=5)).isoformat())
        event = dict(action="completed",repository=dict(full_name=n.REPO),workflow_run=run)
        artifact = dict(name="linked-readiness",id=1,expired=False,created_at=self.t.isoformat(),
                        size_in_bytes=len(blob),digest="sha256:"+sha256(blob).hexdigest(),
                        workflow_run=dict(id=50,head_sha=run["head_sha"],head_branch="main",
                                          repository_id=1477661963,head_repository_id=1477661963))
        def read(now,live):
            with patch.object(n,"api",side_effect=[live,dict(total_count=1,artifacts=[artifact]),blob]):
                return n.trusted(event,now)
        self.assertEqual(read(self.t,run)[0],self.paper)
        for now,live in [(self.t+timedelta(hours=4),run),(self.t,dict(run,run_attempt=3)),
                         (self.t,dict(run,head_branch="other"))]:
            with self.assertRaises(ValueError):
                read(now,live)
        artifact["created_at"] = (self.t-timedelta(days=1)).isoformat()
        with self.assertRaises(ValueError):
            read(self.t,run)
        artifact["name"] = "wrong"
        with self.assertRaises(ValueError):
            read(self.t,run)

    def test_failed_claim_no_outbox(self):
        self.open("ONE",1)
        with patch.dict(os.environ,GITHUB_EVENT_PATH=str(self.folder/"event")), \
                patch.object(n,"trusted",return_value=(self.paper,self.j,dict(run_number=92,run_attempt=1))), \
                patch.object(n,"api",side_effect=[dict(sha="1"*40,content=n.base64.b64encode(
                    json.dumps(self.cursor).encode())),dict(path=".github/workflows/portfolio-paper-telegram.yml",
                    state="active",created_at=self.cutoff.isoformat()),RuntimeError("conflict")]):
            (self.folder/"event").write_text("{}")
            with self.assertRaises(RuntimeError):
                n.claim(self.folder)
            self.assertFalse((self.folder/"outbox").exists())


if __name__=="__main__":
    unittest.main()
