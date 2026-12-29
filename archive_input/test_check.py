import sys,subprocess,tempfile,unittest,json,zipfile,warnings
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import check as c


class Input(unittest.TestCase):
    def setUp(self):
        self.path=Path(self.enterContext(tempfile.TemporaryDirectory()))/"in.zip"
        self.docs={k:{} for k in c.gate.REQUIRED}
        self.docs["state-sha.txt"]="a"*40
        fills=[]
        positions={}
        rows=[]
        quotes={}
        at="2025-01-01T00:00:00+00:00"
        self.at=at
        for i in range(41):
            t="T"+str(i)
            n=1 if i<35 else -1
            fills.append(dict(ticker=t,id=str(i),at=at,quote=at,price="10",qty=n,
                              execution_allowed=False,indicative=True,reason="PRIVATE_CANARY"))
            positions[t]=dict(avg="10",mark="10",mark_at=at,qty=n,execution_allowed=False)
            rows.append(dict(ticker=t,direction=c.side(n),opened_at=at,entry_price="10",mark="10",qty=1))
            quotes[t]=dict(timestamp="2024-12-31T23:55:00Z",bid=10,ask=10)
        flags=dict(research_only=True,trading_enabled=False)
        self.docs[c.PAPER]=dict(**flags,status="indicative_paper_pilot",observed_at=at,
            book=dict(last=at,positions=positions,fills=fills))
        self.docs[c.JOURNAL]=dict(**flags,open_positions=rows,closed_trades=[])
        self.docs[c.QUOTES]=dict(**flags,quotes=quotes)

    def cli(self,ok=False,extra=None,tamper=False,link=False):
        with warnings.catch_warnings(),zipfile.ZipFile(self.path,"w",zipfile.ZIP_DEFLATED) as z:
            warnings.simplefilter("ignore",UserWarning)
            for k,v in self.docs.items():
                name=zipfile.ZipInfo(k)
                if link and k==c.PAPER:
                    name.external_attr=0o120777<<16
                z.writestr(name,v if isinstance(v,str) else json.dumps(v))
            if extra:
                z.writestr(extra,"{}")
        pin=c.gate.digest(self.path.read_bytes())
        if tamper:
            self.path.write_bytes(self.path.read_bytes()+b"x")
        result=subprocess.run([sys.executable,"-I","-S","-B",c.__file__,"--zip",self.path,
            "--run","1","--artifact","2","--observed",self.at,"--sha256",pin],capture_output=True)
        self.assertEqual(result.returncode,0 if ok else 2)
        self.assertFalse(result.stderr or b"PRIVATE_CANARY" in result.stdout)
        return json.loads(result.stdout)

    def test_unknown(self):
        r=self.cli(True)
        self.assertEqual(r["historical_quotes"]["stale"],41)
        self.assertEqual(r["entry_eligible"],0)
        self.assertIn("candles",r["blocked"])
        self.assertIn("benchmark",r["blocked"])
        self.docs[c.QUOTES]["quotes"]={}
        self.assertEqual(self.cli(True)["historical_quotes"]["unknown"],41)

    def test_archive(self):
        self.cli(extra=c.PAPER)
        self.cli(extra="../evil")
        self.cli(link=True)
        self.cli(tamper=True)

    def test_bad_source(self):
        self.docs.pop("state-sha.txt")
        self.cli()

    def test_json(self):
        self.docs["report.json"]='{"a":1,"a":2}'
        self.cli()

    def test_ledger(self):
        self.docs[c.PAPER]["book"]["positions"]["T1"]["qty"]=-1
        self.cli()

    def test_anchor(self):
        self.docs[c.PAPER]["book"]["fills"][2]["id"]="1"
        self.cli()

    def test_journal_clock(self):
        self.docs[c.JOURNAL]["open_positions"][0]["opened_at"]="2024-01-01T00:00:00Z"
        self.cli()

    def partial(self, expected=3, extra=None, tamper=False, **changes):
        from unittest.mock import patch
        from contextlib import redirect_stdout
        from io import StringIO
        self.cli(extra=extra)  # Same bytes without the special pin must fail.
        pin=c.gate.digest(self.path.read_bytes())
        if tamper:
            self.path.write_bytes(self.path.read_bytes()+b"x")
        args=dict(run=c.RUN, artifact=18096824664, observed=self.at, sha256=pin)
        args.update(changes)
        argv=["check","--zip",str(self.path)]
        for key,value in args.items():
            argv.extend(["--"+key,str(value)])
        out=StringIO()
        with patch.object(c,"SHA",pin),patch.object(c,"OBS",self.at),patch.object(sys,"argv",argv),redirect_stdout(out):
            if expected==3:
                self.assertEqual(c.main(),3)
            else:
                with self.assertRaises(SystemExit) as err:
                    c.main()
                self.assertEqual(err.exception.code,2)
        self.assertNotIn("PRIVATE_CANARY",out.getvalue())
        return json.loads(out.getvalue())

    def test_partial(self):
        del self.docs[c.ADVISORY]
        r=self.partial()
        self.assertEqual(r["status"],"historical_partial")
        self.assertEqual(r["missing"],[c.ADVISORY])
        self.assertFalse(r["migration"] or r["trade_enabled"] or r["draft"] or r["entry_eligible"])
        self.assertIn(c.ADVISORY,c.gate.REQUIRED)

    def test_partial_binding(self):
        del self.docs[c.ADVISORY]
        for change in (dict(run=1),dict(artifact=2),dict(observed=c.OBS),dict(sha256="0"*64),dict(tamper=True)):
            self.partial(2,**change)

    def test_partial_layout(self):
        del self.docs[c.ADVISORY]
        self.partial(2,extra="extra")
        del self.docs["report.json"]
        self.partial(2)
        self.partial(2,extra="../report.json")
        self.partial(2,extra=c.PAPER)

    def test_partial_quotes(self):
        del self.docs[c.ADVISORY]
        self.docs[c.QUOTES]["quotes"]["T0"]["timestamp"]=self.at
        self.partial(2)

if __name__=="__main__":
    unittest.main()
