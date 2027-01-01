import os
import subprocess
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import source as s

ROOT = Path('.github/workflows')
READY = (ROOT / s.READY).read_text()
CC = 'control-center-portfolio-sync.yml'
TG = 'portfolio-paper-telegram.yml'


class Clock(TestCase):
    def run_clock(self, instant):
        script=READY.split('      - id: clock\n        run: |\n')[1].split('      - uses:')[0]
        with TemporaryDirectory() as d:
            out=Path(d)/'out'
            subprocess.run(['bash','-eu','-c','date(){ command date -d "$WHEN" "$@"; }\n'+script],
                           env=dict(os.environ,WHEN=instant,GITHUB_OUTPUT=str(out)),check=True)
            return out.read_text().strip()

    def test_boundary(self):
        for at in ['2026-12-30T20:59:59Z','2027-01-03T21:00:00Z','2027-01-04T14:21Z','2027-12-31T12:00Z']:
            self.assertEqual(self.run_clock(at),'closed=no')

    def test_closed(self):
        for at in ['2026-12-30T21:00Z','2026-12-31T14:21Z','2027-01-01T14:21Z',
                   '2027-01-02T14:21Z','2027-01-03T20:59:59Z']:
            self.assertEqual(self.run_clock(at),'closed=yes')

    def test_contract(self):
        self.assertLess(READY.index('id: clock'),READY.index('checkout@'))
        self.assertIn("github.event.schedule == '21 14 * * 1-5' && success()",READY)
        self.assertIn('gh run download "$id" -n linked-readiness -D previous-paper',READY)
        for wf,job in [(s.READY,'linked'),(s.OCR,'ocr'),(TG,'notify'),(CC,'publish')]:
            header,body=(ROOT/wf).read_text().split('\n  '+job+':\n')
            self.assertNotIn('secrets.',header)
            self.assertIn(s.MARK,header)
            self.assertTrue(body.startswith("    needs: holiday_gate\n    if: needs.holiday_gate.outputs.source != ''"))
            self.assertNotIn('portfolio-readiness.yml -b main -s success',body)
            if wf!=s.READY:
                self.assertIn('portfolio_holiday/source.py current',header)
                self.assertIn('github.event.workflow_run.id',header)

    def test_consumers(self):
        refs={p.name for p in ROOT.glob('*.y*ml') if any(
              key in p.read_text().lower() for key in ('linked-readiness','portfolio readiness','portfolio-readiness.yml','portfolio-filing-ocr.yml','portfolio-filing-diagnostics'))}
        print('workflow references',sorted(refs))
        self.assertEqual(refs,{s.READY,s.OCR,TG,CC})


class Resolve(TestCase):
    def setUp(self):
        self.wf=s.READY
        self.mark=s.MARK
        self.status='success'
        self.items=[]
        self.body='skipped'
        self.clock=self.enterContext(patch.object(s,'datetime'))
        self.clock.now.return_value=datetime.fromisoformat('2027-01-04T11:00:00+03:00')
        self.mock=self.enterContext(patch.object(s,'api',side_effect=self.api))

    def api(self,path):
        if path.startswith('workflows/'):
            return dict(workflow_runs=[dict(id=i,run_number=i) for i in [1,2,3]])
        run=int(path.split('/')[1])
        if 'artifacts?' in path:
            name='linked-readiness' if self.wf==s.READY else 'portfolio-filing-diagnostics'
            items=self.items if run!=1 else [dict(name=name,expired=False)]
            return dict(total_count=len(items),artifacts=items)
        if 'jobs?' in path:
            return dict(total_count=2,jobs=[
                dict(name='holiday_gate',steps=[dict(name=self.mark,conclusion='success')],conclusion='success'),
                dict(name='linked' if self.wf==s.READY else 'ocr',conclusion=self.body)])
        return dict(id=run,run_attempt=1,path='.github/workflows/'+self.wf,head_branch='main',
                    head_repository=dict(full_name=s.REPO),status='completed',conclusion=self.status)

    def test_event(self):
        self.assertIsNone(s.resolve('current','3'))
        self.assertIsNone(s.resolve('current'))
        self.assertEqual(s.resolve('current','1'),1)

    def test_push(self):
        self.clock.now.return_value=datetime.fromisoformat('2027-01-01T10:00+03:00')
        self.assertIsNone(s.resolve('current'))
        self.mock.assert_not_called()

    def test_restore(self):
        self.assertEqual(s.resolve('history'),1)
        self.wf=s.OCR
        self.assertEqual(s.resolve('ocr-history'),1)

    def test_failed(self):
        self.status='failure'
        for event in ('','3'):
            with self.assertRaises(ValueError):
                s.resolve('current',event)

    def test_missing(self):
        self.mark='other'
        with self.assertRaises(ValueError):
            s.resolve('history')
        self.mark=s.MARK
        self.body='success'
        with self.assertRaises(ValueError):
            s.resolve('history')

    def test_bad_archive(self):
        for rows in [[dict(name='other')],[dict(name='linked-readiness',expired=True)],
                     [dict(name='linked-readiness',expired=False)]*2]:
            self.items=rows
            with self.assertRaises(ValueError):
                s.resolve('history')

    def test_optional_recovery(self):
        ocr=(ROOT/s.OCR).read_text()
        self.assertIn('id: prior\n        continue-on-error: true',ocr)
        self.assertIn('test -s research-dispatch-results/previous.json || exit 1',ocr)

    def test_cli_marker(self):
        with TemporaryDirectory() as root:
            stub=Path(root)/'gh'
            stub.write_text("""#!/bin/sh
case "$2" in
  */artifacts*) echo '{"total_count":0,"artifacts":[]}' ;;
  */jobs*) echo '{"total_count":2,"jobs":[{"name":"holiday_gate","conclusion":"success","steps":[{"name":"moex-holiday-no-ledger-2027-v1","conclusion":"success"}]},{"name":"linked","conclusion":"skipped"}]}' ;;
  */runs/7) echo '{"id":7,"path":".github/workflows/portfolio-readiness.yml","head_repository":{"full_name":"vkazarin763-cloud/moex-portfolio-system"},"head_branch":"main","status":"completed","conclusion":"success","run_attempt":1}' ;;
  *) exit 1 ;;
esac
""")
            stub.chmod(0o700)
            out=Path(root)/'output'
            subprocess.run(['python3','-I','-S','-B','portfolio_holiday/source.py','current'],
                           env=dict(PATH=root+':/usr/bin',GITHUB_OUTPUT=str(out),EVENT_RUN='7'),check=True)
            self.assertEqual(out.read_text(),'run=\n')
