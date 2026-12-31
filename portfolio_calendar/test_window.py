from datetime import datetime
from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
import window as w


class Calendar(TestCase):
    def check(self, stamp, status):
        with patch.object(w,'api',side_effect=AssertionError):
            self.assertEqual(w.outputs('clock',datetime.fromisoformat(stamp)),
                             dict(reason=status,ready='yes' if status=='OPEN' else 'no'))

    def test_closed(self):
        for day in ('2026-12-31','2027-01-01','2027-01-02','2027-01-03'):
            self.check(day+'T07:30:49+03:00','CLOSED')
        self.check('2027-01-03T20:59:59+00:00','CLOSED')

    def test_scope(self):
        self.check('2027-01-05T11:30:00+03:00','UNKNOWN')
        self.check('2027-01-04T11:30:00','UNKNOWN')
        for hour in ('07:30','10:04','18:10','21:30'):
            self.check('2027-01-04T'+hour+':00+03:00','OUTSIDE_WINDOW')
        for hour in ('10:05','11:30','16:30','17:21','18:09'):
            self.check('2027-01-04T'+hour+':00+03:00','OPEN')

    def test_expired(self):
        with self.assertRaises(SystemExit):
            w.outputs('recheck',datetime.fromisoformat('2027-01-05T11:30:00+03:00'))

    def test_jobs(self):
        root=Path('.github/workflows')
        for wf,job in [('portfolio-readiness','linked'),('portfolio-filing-ocr','ocr'),
                       ('control-center-portfolio-sync','publish'),('portfolio-paper-telegram','notify')]:
            text=(root/(wf+'.yml')).read_text()
            gate,body=text.split('\n  '+job+':\n')
            self.assertNotIn('secrets.',gate)
            self.assertIn(w.MARK,gate)
            self.assertTrue(body.startswith("    needs: calendar_gate\n    if: needs.calendar_gate.outputs.ready == 'yes'"))
            if job=='linked':
                self.assertLess(body.index('window.py recheck'),body.index('secrets.'))
                self.assertIn('2517c64d4ad7d39108fbd0fb1d4f8367d4750c6e',body)


class Archive(TestCase):
    def setUp(self):
        self.ocr=False
        self.items=[]
        self.mark=w.MARK
        self.enterContext(patch.object(w,'api',side_effect=self.api))

    def api(self,path):
        if path.startswith('workflows/'):
            return dict(workflow_runs=[dict(id=i,run_number=i) for i in (1,2)])
        run=int(path.split('/')[1])
        if 'artifacts?' in path:
            a=self.items if run==2 else [dict(name='portfolio-filing-diagnostics' if self.ocr else 'linked-readiness',expired=False)]
            return dict(total_count=len(a),artifacts=a)
        if 'jobs?' in path:
            return dict(total_count=2,jobs=[
                dict(name='calendar_gate',conclusion='success',steps=[dict(name=self.mark,conclusion='success')]),
                dict(name='ocr' if self.ocr else 'linked',conclusion='skipped')])
        return dict(id=run,head_branch='main',head_repository=dict(full_name=w.REPO),
                    path='.github/workflows/'+('portfolio-filing-ocr' if self.ocr else 'portfolio-readiness')+'.yml',
                    conclusion='success',run_attempt=1)

    def test_skip_consumers(self):
        for mode in ('ocr','publish','notify'):
            self.assertEqual(w.outputs(mode,None,'2')['ready'],'no')
            self.assertEqual(w.outputs(mode,None,'1')['source'],1)
        self.assertIsNone(w.latest())

    def test_restore(self):
        self.assertEqual(w.outputs('restore',None)['prior'],1)
        self.ocr=True
        self.assertEqual(w.outputs('ocr_history',None)['prior'],1)

    def test_no_silent_fallback(self):
        self.mark='unrelated'
        for self.items in ([],[dict(name='linked-readiness',expired=True)],
                           [dict(name='linked-readiness',expired=False)]*2):
            with self.assertRaises(ValueError):
                w.latest(restore=True)
