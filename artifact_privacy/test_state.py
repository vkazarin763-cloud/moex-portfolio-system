import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import gate
import state
from test_gate import fixture, iso, SECRET

SCRIPT = Path(__file__).with_name("state.py")


def attest(seq, anchor, raw, metadata, prior=state.ZERO):
    # Test-only authority. No equivalent receipt issuer in the store.
    h = dict(schema="head/1",status="committed",seq=seq,baseline41=anchor,sha256=gate.digest(raw))
    aux = gate.canonical(metadata)
    chain = state.chain_hash(prior,raw,aux,gate.canonical(h))
    return (gate.canonical(dict(schema="state/1",head=h,chain=chain)),raw,aux)


def cycles(now):
    h,seed,close = fixture(now)
    anchor = h["baseline41"]
    meta = dict(monitor=dict(seq=1,error=SECRET),cursors=dict(ocr=0,sync=0,alerts=1),
                notifications={str(i):"baseline" for i in range(41)})
    first = attest(1,anchor,seed,meta)
    meta["monitor"]["seq"]=2
    meta["cursors"].update(ocr=1,alerts=2)
    meta["notifications"]["close"]="claimed"
    second = attest(2,anchor,gate.canonical(close),meta,state.unpack(first[0])[1])
    close.update(seq=3,run=3,parent=gate.digest(second[1]))
    name="experimental-paper.json"
    p=json.loads(close["files"][name])
    p["observed_at"]=p["book"]["last"]=iso(now-1)
    close["files"][name]=json.dumps(p)
    meta["monitor"]["seq"]=3
    meta["cursors"]["alerts"]=3
    meta["notifications"]["close"]="ambiguous"
    third=attest(3,anchor,gate.canonical(close),meta,state.unpack(second[0])[1])
    return first,second,third


def worker(root,event,prev,crash):
    def stop(stage):
        if stage==crash:
            os._exit(73)
    state.commit(root,*event,previous_trust=prev,hook=stop)


class Store(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base=Path(d.name).resolve()
        self.root=self.base/"store"
        self.a,self.b,self.c=cycles(int(time.time()))
        state.initialize(self.root)
        state.commit(self.root,*self.a)

    def append(self):
        state.commit(self.root,*self.b,previous_trust=self.a[0])

    def next(self):
        state.commit(self.root,*self.c,previous_trust=self.b[0])

    def cli(self,op,entry,prev=b"",ok=True):
        for name,raw in zip(("raw","meta","prev"),(*entry[1:],prev)):
            (self.base/name).write_bytes(raw)
        result=subprocess.run(["bash","-c",
            'python3 -I -S -B "$1" "$2" "$3" 3<raw 4<meta 5<prev',
            "test",str(SCRIPT),op,str(self.root)],cwd=self.base,input=entry[0],
            capture_output=True,timeout=15)
        self.assertFalse(bool(result.stderr) or SECRET.encode() in result.stdout)
        self.assertEqual(result.returncode,0 if ok else 2)
        if not ok:
            self.assertTrue(result.stdout.strip()==b'{"status":"blocked"}')
        return result.stdout

    def test_cli(self):
        self.root=self.base/"cli"
        self.cli("init",self.a)
        self.cli("seed",self.a)
        self.cli("export",self.a,ok=False)
        for _ in range(2):
            self.cli("append",self.b,self.a[0])
        out=json.loads(self.cli("export",self.b))
        self.assertEqual(out,gate.preflight(state.unpack(self.b[0])[0],self.a[1],self.b[1],time.time()))
        self.cli("append",self.c,self.b[0])
        self.cli("export",self.b,ok=False)
        self.cli("append",self.b,self.a[0],ok=False)
        self.assertEqual(json.loads(self.cli("export",self.c))["new_fills"],0)

    def test_backup(self):
        self.append()
        self.next()
        backup=self.base/"backup"
        state.backup(self.root,backup,self.c[0])
        recovered=self.base/"restored"
        state.backup(backup,recovered,self.c[0])
        with state.database(recovered,"ro") as db:
            self.assertTrue(list(db.execute("SELECT raw,aux FROM revisions ORDER BY seq")) ==
                            [x[1:] for x in (self.a,self.b,self.c)])
            with self.assertRaises(sqlite3.Error):
                db.execute("DELETE FROM revisions")
        raw,aux,_=state.restore(recovered,self.c[0])
        self.assertTrue(raw==self.c[1])
        self.assertEqual(aux["notifications"]["close"],"ambiguous")
        with self.assertRaises(FileExistsError):
            state.backup(self.root,backup,self.c[0])

    def test_conflict(self):
        self.append()
        self.cli("append",(self.b[0],self.b[1]+b" ",self.b[2]),self.a[0],False)
        self.assertTrue(state.restore(self.root,self.b[0])[0]==self.b[1])

    def test_concurrent_duplicate(self):
        ctx=multiprocessing.get_context("fork")
        jobs=[ctx.Process(target=worker,args=(self.root,self.b,self.a[0],None)) for _ in range(3)]
        for job in jobs:
            job.start()
        for job in jobs:
            job.join(10)
            self.assertEqual(job.exitcode,0)
        self.assertTrue(state.restore(self.root,self.b[0])[0]==self.b[1])

    def test_process_death(self):
        for stage in ("before","after"):
            job=multiprocessing.get_context("fork").Process(
                target=worker,args=(self.root,self.b,self.a[0],stage))
            job.start()
            job.join(10)
            self.assertEqual(job.exitcode,73)
            exp=self.a if stage=="before" else self.b
            raw,aux,_=state.restore(self.root,exp[0])
            self.assertTrue(raw==exp[1] and gate.canonical(aux)==exp[2])
        self.append()

    def test_cursor_and_monitor(self):
        self.append()
        for key,value in (("monitor",dict(seq=2)),("cursors",dict(ocr=0,sync=0,alerts=2)),
                          ("notifications",{})):
            aux=gate.decode(self.c[2])
            aux[key]=value
            bad=attest(3,gate.decode(self.c[0])["head"]["baseline41"],self.c[1],aux,
                       state.unpack(self.b[0])[1])
            self.cli("append",bad,self.b[0],False)
        self.next()

    def test_owner_mode_and_links(self):
        path=self.root/state.NAME
        self.assertEqual(self.root.stat().st_mode & 0o777,0o700)
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        with patch.object(os,"geteuid",return_value=os.geteuid()+1):
            with self.assertRaises(ValueError):
                state.restore(self.root,self.a[0])
        self.root.chmod(0o755)
        self.cli("append",self.b,self.a[0],False)
        self.root.chmod(0o700)
        path.chmod(0o644)
        self.cli("append",self.b,self.a[0],False)
        path.chmod(0o600)
        path.rename(self.base/"target")
        path.symlink_to(self.base/"target")
        self.cli("append",self.b,self.a[0],False)

    def test_directory_link_and_missing(self):
        real=self.root
        self.root=self.base/"missing"
        self.cli("append",self.b,self.a[0],False)
        self.assertFalse(self.root.exists())
        self.root.symlink_to(real)
        self.cli("append",self.b,self.a[0],False)

    def test_expiry(self):
        self.append()
        with self.assertRaises(ValueError):
            state.restore(self.root,self.b[0],time.time()+97*3600)

    def test_corrupt_history(self):
        self.append()
        self.next()
        with state.database(self.root,"rw") as db:
            with self.assertRaises(sqlite3.Error):
                db.execute("UPDATE revisions SET raw=x'00'")
            trigger=db.execute("SELECT sql FROM sqlite_schema WHERE name='frozen_update'").fetchone()[0]
            db.execute("DROP TRIGGER frozen_update")
            db.execute("UPDATE revisions SET raw=x'00' WHERE seq=1")
            db.execute(trigger)
        self.cli("export",self.c,ok=False)

    def test_missing_revision(self):
        self.append()
        self.next()
        with state.database(self.root,"rw") as db:
            trigger=db.execute("SELECT sql FROM sqlite_schema WHERE name='frozen_delete'").fetchone()[0]
            db.execute("DROP TRIGGER frozen_delete")
            db.execute("DELETE FROM revisions WHERE seq=2")
            db.execute(trigger)
        self.cli("export",self.c,ok=False)

    def test_bad_authority(self):
        self.append()
        for trust in (b"",b"{",self.a[0],self.c[0],gate.canonical(gate.decode(self.b[0])["head"])):
            self.cli("export",(trust,*self.b[1:]),ok=False)

    def test_valid_competing_revision(self):
        self.append()
        aux=gate.decode(self.b[2])
        aux["monitor"]["other"]=True
        competitor=attest(2,gate.decode(self.b[0])["head"]["baseline41"],self.b[1],aux,
                          state.unpack(self.a[0])[1])
        self.cli("append",competitor,self.a[0],False)
        self.assertTrue(state.restore(self.root,self.b[0])[0]==self.b[1])

    def test_backup_cannot_override_new_head(self):
        self.append()
        older=self.base/"older"
        state.backup(self.root,older,self.b[0])
        self.next()
        with self.assertRaises(ValueError):
            state.restore(older,self.c[0])
        state.commit(older,*self.c,previous_trust=self.b[0])
        self.assertTrue(state.restore(older,self.c[0])[0]==self.c[1])

    def test_rollback_on_failure(self):
        def fail(stage):
            if stage=="before":
                raise RuntimeError("synthetic")
        with self.assertRaises(RuntimeError):
            state.commit(self.root,*self.b,previous_trust=self.a[0],hook=fail)
        self.assertTrue(state.restore(self.root,self.a[0])[0]==self.a[1])
        self.append()

    def test_wrong_anchor_and_partial(self):
        for key,value in (("baseline41","0"*64),("status","prepared")):
            h=gate.decode(self.b[0])
            h["head"][key]=value
            self.cli("append",(gate.canonical(h),*self.b[1:]),self.a[0],False)
        self.append()
