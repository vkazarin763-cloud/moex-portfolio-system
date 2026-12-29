import multiprocessing as mp
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import budget as b


def route(n=2,t=100):
    return dict(calls=n,tokens=t,billing="free_only")


def config(provider="groq",start=1000):
    return dict(provider=provider,start=start,known=start,stop=start+100,
                metadata="a"*64,calls=3,tokens=150,routes={
                    "tiny:analysis":route(),"tiny:review":route(),"tiny:fallback":route(1)})


def req(i,method="analysis",prompt=30):
    return dict(provider="groq",model="tiny",method=method,attempt=f"{i:064x}",
                prompt=prompt,max_output=20)


def send(root,c,i,**kw):
    raw=b.canonical(c)
    return b.reserve(root,raw,b.digest(raw),**req(i,**kw))


def race(root,c,i):
    try:
        send(root,c,i)
    except Exception:
        os._exit(2)
    os._exit(0)


class TestBudget(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/"private"
        b.initialize(self.root)
        self.c=config()
        mock=patch.object(time,"time",return_value=1010)
        self.clock=mock.start()
        self.addCleanup(mock.stop)

    def take(self,i,**kw):
        return send(self.root,self.c,i,**kw)

    def blocked(self,i,**kw):
        with self.assertRaises((ValueError,KeyError)):
            self.take(i,**kw)

    def test_last_slot_process_death(self):
        self.c["calls"]=1
        jobs=[mp.get_context("fork").Process(target=race,args=(self.root,self.c,i)) for i in (1,2)]
        for j in jobs:
            j.start()
        for j in jobs:
            j.join(10)
        self.assertEqual(sorted(j.exitcode for j in jobs),[0,2])
        self.blocked(3)

    def test_independent_pin(self):
        raw=b.canonical(self.c)
        for pin in ("","a"*64):
            with self.assertRaises(ValueError):
                b.reserve(self.root,raw,pin,**req(1))
        self.c["routes"]["tiny:fallback"]["billing"]="paid"
        self.blocked(2,method="fallback")

    def test_methods(self):
        self.take(1,method="fallback")
        self.blocked(2,method="fallback")
        self.blocked(3,method="auto")
        self.take(4)
        self.take(5)
        self.blocked(6,method="review")

    def test_no_refund(self):
        for i,status in enumerate(("timeout","failed","unknown")):
            a=self.take(i,method="review" if i==2 else "analysis")
            b.settle(self.root,a,status)
            b.settle(self.root,a,status)
            with self.assertRaises(ValueError):
                b.settle(self.root,a,"ok",0)
        self.blocked(4,method="fallback")

    def test_estimates(self):
        self.blocked(1,prompt=-1)
        self.blocked(2,prompt=81)
        a=self.take(3,prompt=31)
        b.settle(self.root,a,"ok",1)
        self.blocked(4)
        self.blocked(3,method="review")

    def test_overrun(self):
        b.settle(self.root,self.take(1),"ok",51)
        self.blocked(2,method="review")

    def test_latch(self):
        b.settle(self.root,self.take(1),"429")
        self.blocked(2)
        self.c["calls"]=4
        self.blocked(3)
        self.clock.return_value=1100
        self.c=config(start=1100)
        self.take(4)

    def test_clock(self):
        self.take(1)
        self.clock.return_value=1009
        self.blocked(2)
        self.clock.return_value=1100
        self.blocked(2)
        self.clock.return_value=1099
        self.blocked(2)

    def test_shared(self):
        self.c.update(tokens=200000,routes={"tiny:analysis":route(2,200000)})
        self.take(1,prompt=149980)
        self.clock.return_value=1100
        self.c=config(start=1100)
        self.blocked(2)
        self.c=config("gigachat")
        self.c.update(routes={"tiny:fallback":route()})
        raw=b.canonical(self.c)
        with self.assertRaises(ValueError):
            b.reserve(self.root,raw,b.digest(raw),**dict(req(3,"fallback"),provider="gigachat"))
        f=config("finam",1100)
        f.update(routes={"trade-api:LastQuote":route(1,0)},tokens=0)
        raw=b.canonical(f)
        b.reserve(self.root,raw,b.digest(raw),"finam","trade-api","LastQuote","b"*64,0,0)

    def test_cli(self):
        c=config(start=int(time.time_ns()/10**9)-1)
        raw=b.canonical(c)
        for name,data in (("pin",b.digest(raw).encode()),("config",raw)):
            (self.root.parent/name).write_bytes(data)
        for expected in (0,2):
            r=subprocess.run(['sh','-c','exec "$@" 3<pin 4<config','sh',sys.executable,
                '-I','-S','-B',str(Path(b.__file__).resolve()),'reserve',str(self.root)],
                cwd=self.root.parent,input=b.canonical(req(1)),capture_output=True)
            self.assertEqual((r.returncode,r.stdout,r.stderr),
                             (expected,b'blocked\n' if expected else b'committed\n',b''))
