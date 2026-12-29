import unittest
from unittest.mock import patch
import tempfile
import subprocess
import sys
import json
import sqlite3
from .__main__ import scan, demo, digest


class Monitor(unittest.TestCase):
    def setUp(self):
        self.m,self.p,self.t=demo()
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

    def read(self,cap=20,**kw):
        return scan(self.db,self.m,digest(self.m),lambda *_:dict(self.p,**kw),self.t,cap)

    def test_revision(self):
        self.assertEqual(self.read()["alerts"],3)
        self.assertEqual(self.read()["duplicates"],3)
        row=self.p["items"][0]
        row["title"]="other"
        self.assertEqual(self.read()["status"],"version_conflict")
        row["version"]=2
        self.assertEqual(self.read()["alerts"],1)
        row.update(version=3,deleted=True,symbols=[])
        r=self.read()
        self.assertIn("withdrawn",[x["reason"] for x in r["latest"]])
        self.assertEqual(r["pending"],3)
        self.assertEqual(self.read()["alerts"],0)

    def test_watch(self):
        self.m["assets"][0]["role"]="WATCH"
        r=self.read()
        self.assertTrue(r["shadow_blocked"])
        self.assertEqual(r["latest"][0]["action"],"block_shadow_entry")
        self.assertFalse(r["trade_enabled"])
        self.assertEqual(r["confirmed_events"],0)

    def test_failure(self):
        for change in [dict(status=429),dict(complete=False),dict(next_cursor="more"),
                       dict(symbols=[]),dict(axis="published_at")]:
            r=self.read(**change)
            self.assertEqual((r["alerts"],r["pending"],r["until"]),(0,0,self.m["start"]))
        self.assertEqual(self.read()["alerts"],3)

    def test_missed(self):
        self.read()
        self.t+=5400
        self.m["expires"]=self.t+3600
        self.assertEqual(self.read()["lag_s"],5400)
        self.assertEqual(self.read(window=[self.m["start"],self.t-1800])["lag_s"],1800)
        self.assertEqual(self.read(window=[self.t-5400,self.t],items=[])["lag_s"],0)

    def test_invalid(self):
        self.p["items"][0].update(symbols=[],title="TEST дефолт")
        self.assertEqual(self.read()["status"],"unmapped_material")
        self.p["items"][0].update(received_at=self.t+1)
        self.assertEqual(self.read()["status"],"time")
        with self.assertRaises(ValueError):
            scan(self.db,self.m,"bad",None,self.t)
        self.m["expires"]=self.t-1
        with self.assertRaises(ValueError):
            self.read()

    def test_late(self):
        self.p["items"][0]["published_at"]=self.t-86400
        self.assertEqual(self.read()["alerts"],3)

    def test_budget(self):
        self.assertEqual(self.read(0)["calls"],0)
        self.assertEqual(self.read(1,status=429)["status"],"rate_limit")
        self.assertEqual(self.read(1)["calls"],0)

    def test_deadline(self):
        with patch("time.monotonic",side_effect=[0,0,0,16]):
            self.assertEqual(self.read()["status"],"timeout")

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            cmd=[sys.executable,"-B","-m","news_monitor","--private",d,"--demo"]
            a,b=[json.loads(subprocess.check_output(cmd)) for _ in range(2)]
            self.assertEqual((a["alerts"],b["alerts"],b["pending"]),(3,0,3))
            self.assertEqual(a["latest"][0]["action"],"review_requested")
            self.assertNotIn("TEST",json.dumps(a))

    def test_pinned_cli(self):
        import hashlib
        import time
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            t=int(time.time())-2
            m=dict(self.m,start=t-900,expires=t+3600)
            def save(name,obj):
                raw=json.dumps(obj).encode()
                (root/name).write_bytes(raw)
                return hashlib.sha256(raw).hexdigest()
            pin=save("m",m)
            page=dict(self.p,window=[t-900,t],items=[])
            bp=save("b",dict(at=t,manifest_sha256=pin,pages=[page]))
            cmd=[sys.executable,"-B","-m","news_monitor","--private",root/"db",
                 "--manifest",root/"m","--manifest-pin",pin,"--daily","1",
                 "--batch",root/"b","--batch-pin",bp]
            r=json.loads(subprocess.check_output(cmd))
            self.assertEqual(r["live_coverage"],"unknown")
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,3)
            (root/"m").write_bytes(b"{}")
            self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)

    def test_conflict_permutation(self):
        a,b,_=self.p["items"]
        results=[]
        for rows in ([a,dict(a,title="other"),b],[b,dict(a,title="other"),a]):
            db=sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            def run(items):
                return scan(db,self.m,digest(self.m),lambda *_:dict(self.p,items=items),self.t,20)
            r=run(rows)
            self.assertEqual((r["quarantined"],r["pending"],r["alerts"]),(2,1,1))
            self.assertEqual(r["until"],self.m["start"])
            self.assertEqual(run([a,b])["alerts"],0)
            self.assertEqual(run([])["coverage"],"unknown")
            self.assertEqual(db.execute("SELECT id FROM versions").fetchall(),[(2,)])
            results.append(r)
        self.assertEqual(*results)

    def test_existing_version_bytes(self):
        self.read()
        before=self.db.execute("SELECT * FROM versions").fetchall()
        self.p["items"][0]["language"]="ru"
        r=self.read()
        self.assertEqual(r["status"],"version_conflict")
        self.assertEqual(self.db.execute("SELECT * FROM versions").fetchall(),before)
        self.assertTrue(r["shadow_blocked"])

    def test_unmatched_preserves_other(self):
        a,b,d=self.p["items"]
        self.m["assets"].append(dict(ticker="ABC",symbol="ABC@MISX",role="LONG"))
        self.p["symbols"].insert(0,"ABC@MISX")
        r=self.read(items=[dict(a,id=False),dict(b,symbols=["UNKNOWN@MISX"]),
                           dict(d,symbols=["ABC@MISX"])])
        self.assertEqual((r["quarantined"],r["pending"],r["alerts"]),(2,1,1))
        self.assertEqual(r["latest"][0]["role"],"LONG")
        self.assertEqual(r["coverage"],"unknown")

    def test_priority_before_limit(self):
        from .__main__ import watch_packet
        a=self.p["items"][0]
        rows=[dict(a,id=i,title="Прогноз") for i in range(1,16)]
        rows.extend(dict(a,id=i,title=t) for i,t in enumerate([
            "ЦБ отозвал лицензию","Лицензия приостановлена","Дефолт",
            "Отчёт МСФО","Реорганизация"],16))
        r=self.read(items=rows)
        self.assertEqual((r["pending"],r["omitted"]),(20,10))
        self.assertCountEqual([x["reason"] for x in r["latest"][:5]],
                              ["license","license","default","reporting","corporate"])
        packet=watch_packet(self.db,{"TEST@MISX":"SHORT"},"TEST@MISX")
        self.assertEqual(len(packet["pending_refs"]),20)
        self.assertEqual(packet["news_status"],"event_watch")
        self.assertFalse(packet["trade_enabled"])

    def test_negation(self):
        rows=[dict(a,title=t) for a,t in zip(self.p["items"],[
            "Лицензия не отозвана","Дефолта нет","Возможен дефолт?"])]
        r=self.read(items=rows)
        self.assertEqual([x["reason"] for x in r["latest"]],["ambiguous"]*3)
        self.assertEqual(r["confirmed_events"],0)
        self.assertTrue(r["shadow_blocked"])

    def test_version_chain(self):
        a=dict(self.p["items"][0],title="Публикация")
        b=dict(a,version=2,title="Исправление")
        d=dict(b,version=3,deleted=True,symbols=[])
        r=self.read(items=[d,a,b])
        self.assertEqual(r["latest"][0]["reason"],"withdrawn")
        self.assertEqual(self.read(items=[a,b,d])["alerts"],0)
        self.assertEqual(self.db.execute("SELECT v FROM review").fetchone(),(3,))
        self.assertEqual(self.read(items=[dict(b,version=4,received_at=self.t-11)])["status"],"time")
        self.assertEqual(self.db.execute("SELECT v FROM review").fetchone(),(3,))

    def test_clock_and_replay(self):
        a,b,d=self.p["items"]
        from datetime import datetime,timezone
        ts=datetime.fromtimestamp(self.t-1,timezone.utc).isoformat(timespec="microseconds")
        row=dict(a,received_at=ts)
        r=self.read(items=[row,dict(b,known_at=self.t-10),dict(d,received_at=self.t)])
        self.assertEqual((r["alerts"],r["quarantined"]),(1,2))
        self.t+=10
        again=self.read(items=[row],window=[self.m["start"],self.t])
        self.assertEqual(again["latest"][0]["known_at"],self.t-10)
        self.assertEqual(again["alerts"],0)

    def test_atomic_fault(self):
        from .__main__ import setup
        setup(self.db)
        self.db.execute("""CREATE TRIGGER crash BEFORE INSERT ON checkpoint
                         BEGIN SELECT RAISE(ABORT,'fault'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.read()
        for name in ("checkpoint","review","versions","links","priority"):
            self.assertEqual(self.db.execute("SELECT count(*) FROM "+name).fetchone(),(0,))
        self.db.execute("DROP TRIGGER crash")
        self.assertEqual(self.read()["alerts"],3)

    def test_gap_recovery_no_downgrade(self):
        a=self.p["items"][0]
        b=dict(a,version=2)
        d=dict(a,version=3,deleted=True)
        r=self.read(items=[d,a])
        self.assertEqual((r["status"],r["until"]),("version_gap",self.m["start"]))
        r=self.read(items=[a,b,d])
        self.assertEqual((r["alerts"],r["status"]),(0,"offline_complete"))
        self.assertEqual(r["latest"][0]["reason"],"withdrawn")

    def test_cross_page_conflict(self):
        a,b,_=self.p["items"]
        pages=iter([dict(self.p,next_cursor="p2",items=[a,b]),
                    dict(self.p,cursor="p2",items=[dict(a,text="changed")])])
        r=scan(self.db,self.m,digest(self.m),lambda *_:next(pages),self.t,20)
        self.assertEqual((r["pending"],r["alerts"],r["status"]),(1,1,"version_conflict"))
        self.assertEqual(r["coverage"],"unknown")
