import yaml,subprocess as sp,json,os,hashlib,io,zipfile,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime,timezone
p=".github/workflows/portfolio-readiness.yml"
base="3b498195e9b406ed42f97e2480910d0a7a490065"
old=sp.check_output(['git','show',base+':'+p],text=True)
new=Path(p).read_text()
def parse(s): return yaml.load(s,Loader=yaml.BaseLoader)
jobs=parse(new)['jobs']
before=parse(old)['jobs']
prepare,send=jobs['evening']['steps']
def script(s):return s['run'].split("\n",1)[1].rsplit("\nPY",1)[0]
class Clock(datetime):
    @classmethod
    def now(cls,tz=None): return cls(2027,1,4,18,55,tzinfo=timezone.utc).astimezone(tz)
class Tests(unittest.TestCase):
    def test_trigger(self):
        self.assertEqual(list(parse(new)['on']),['workflow_dispatch'])
        self.assertEqual(jobs['holiday_gate'],before['holiday_gate'])
        self.assertEqual(parse(new)['permissions'],parse(old)['permissions'])
        self.assertEqual(old[old.index('concurrency:'):old.index('      - name: Send evening')],new[new.index('concurrency:'):new.index('  evening:')])
    def test_isolated(self):
        self.assertEqual(send['env'],before['linked']['steps'][-1]['env'])
        self.assertEqual(jobs['evening']['needs'],'linked')
        self.assertIn('github.run_attempt == 1',jobs['evening']['if'])
        self.assertIn("needs.linked.result == 'success'",jobs['evening']['if'])
        self.assertIn("claimed == 'yes'",send['if'])
        self.assertNotIn('secrets.',str(prepare))
        self.assertEqual(script(prepare).split('stale=b.get')[1].split('assert 0<len')[0].strip(),script(before['linked']['steps'][-1]).split('stale=b.get')[1].split('try:')[0].strip())
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir,os.getcwd())
        os.chdir(tmp.name)
        self.meta=dict(id=10,run_attempt=1,event='workflow_dispatch',head_branch='main',head_sha='test',path=p,head_repository=dict(full_name="vkazarin763-cloud/moex-portfolio-system"),created_at='2027-01-04T18:30:46Z')
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:
            z.writestr('experimental-paper.json',json.dumps(dict(research_only=True,trading_enabled=False,book=dict(equity=1,initial=1,cash=1,positions={},borrow=0,max_drawdown=0),decisions=[])))
            z.writestr('portfolio-quality.json','{}')
            z.writestr('experimental-token-usage.json','{"daily":{"groq":0,"gigachat":0},"runs":[]}')
        self.raw=b.getvalue()
        self.a=dict(name='linked-readiness',expired=False,workflow_run=dict(id=10),id=1,digest='sha256:'+hashlib.sha256(self.raw).hexdigest())
        self.claimed=False
    def mock(self,args,**kw):
        if 'PUT' in args:
            d=json.loads(kw['input'])
            self.assertNotIn('sha',d)
            self.assertEqual(d['branch'],'state/portfolio-evening-v1')
            self.assertTrue(args[4].endswith('/contents/summary/2027-01-04.txt'))
            if self.claimed: raise FileExistsError()
            self.claimed=True
            return b'{"content":{"path":"summary/2027-01-04.txt","type":"file"}}'
        if args[-1].endswith('/zip'): return self.raw
        if 'artifacts?' in args[-1]: return json.dumps(dict(total_count=1,artifacts=[self.a]))
        return json.dumps(self.meta)
    def go(self):
        with patch.dict(os.environ,GITHUB_RUN_ID='10',GITHUB_SHA='test',GITHUB_OUTPUT='output'),patch('datetime.datetime',Clock),patch('subprocess.check_output',self.mock):
            exec(script(prepare),{})
    def test_duplicate(self):
        self.go()
        with self.assertRaises(FileExistsError): self.go()
        self.assertEqual(Path('output').read_text(),'claimed=yes\n')
    def test_off_slot(self):
        for time in ['04:30','08:30','13:30','18:29','18:35']:
            self.meta.update(created_at='2027-01-04T'+time+':00Z')
            with self.assertRaises(SystemExit): self.go()
        self.assertFalse(self.claimed)
    def test_wrong_run(self):
        for k,v in dict(run_attempt=2,head_branch='other',event='schedule',created_at='2027-01-03T18:30:00Z').items():
            with patch.dict(self.meta,{k:v}), self.assertRaises(AssertionError): self.go()
        self.assertFalse(self.claimed)
    def test_artifact(self):
        for k,v in dict(digest='bad',expired=True,workflow_run=dict(id=11)).items():
            with patch.dict(self.a,{k:v}), self.assertRaises(AssertionError): self.go()
        self.assertFalse(self.claimed)
    def test_delivery_mock(self):
        import requests
        self.go()
        with patch('datetime.datetime',Clock),patch.dict(os.environ,TELEGRAM_BOT_TOKEN='fixture',TELEGRAM_CHAT_ID='mock'),patch.object(requests,'post') as post:
            exec(script(send),{})
            self.assertEqual(post.call_count,1)
            self.assertEqual(post.call_args.kwargs['json']['chat_id'],'mock')
unittest.main()
