"""GitHub metadata only. A holiday run is never a data source."""
from datetime import datetime
from zoneinfo import ZoneInfo
import json
import os
import subprocess
import sys

REPO = 'vkazarin763-cloud/moex-portfolio-system'
MARK = 'moex-holiday-no-ledger-2027-v1'
READY = 'portfolio-readiness.yml'
OCR = 'portfolio-filing-ocr.yml'


def api(path):
    return json.loads(subprocess.check_output(
        ['gh', 'api', 'repos/'+REPO+'/actions/'+path], timeout=15))


def page(data, name):
    if data['total_count'] != len(data[name]):
        raise ValueError('incomplete metadata')
    return data[name]


def inspect(run, workflow=READY):
    if type(run) is not int or run <= 0:
        raise ValueError('run id')
    path = f'runs/{run}'
    meta = api(path)
    if not (meta['id'] == run and meta['path'] == '.github/workflows/'+workflow
            and meta['head_repository']['full_name'] == REPO and meta['head_branch'] == 'main'
            and meta['status'] == 'completed' and meta['conclusion'] == 'success'):
        raise ValueError('untrusted or unsuccessful source')
    name, job = ('linked-readiness','linked') if workflow == READY else ('portfolio-filing-diagnostics','ocr')
    items = page(api(path+'/artifacts?per_page=100'),'artifacts')
    matches = [a for a in items if a['name'] == name]
    if len(matches) == 1 and matches[0]['expired'] is False:
        return run
    if items:
        raise ValueError('missing, expired or ambiguous artifact')
    jobs = page(api(path+f"/attempts/{int(meta['run_attempt'])}/jobs?per_page=100"),'jobs')
    gates = [j for j in jobs if j['name']=='holiday_gate']
    bodies = [j['conclusion'] for j in jobs if j['name']==job]
    if (bodies == ['skipped'] and len(gates)==1 and gates[0]['conclusion']=='success'
            and any(s['name'] in (MARK,'no-ai-diagnostic-no-ledger-v1') and s['conclusion']=='success' for s in gates[0]['steps'])):
        return None
    raise ValueError('missing artifact without holiday proof')


def resolve(mode, event=''):
    if mode == 'current' and event:
        return inspect(int(event))
    if mode == 'current' and '2026-12-31' <= datetime.now(ZoneInfo('Europe/Moscow')).date().isoformat() <= '2027-01-03':
        return None  # manual / CC push racing the first holiday readiness
    wf = OCR if mode == 'ocr-history' else READY
    # Historical recovery alone may walk through explicit skips.
    query = '&status=success' if mode != 'current' else ''
    rows = api(f'workflows/{wf}/runs?branch=main{query}&per_page=100')['workflow_runs']
    for r in sorted(rows, key=lambda x:x['run_number'], reverse=True):
        source = inspect(r['id'], wf)
        if source or mode == 'current':
            return source
    raise ValueError('no recoverable archive')


if __name__ == '__main__':
    mode, = sys.argv[1:]
    if mode not in ('current','history','ocr-history'):
        raise SystemExit(2)
    source = resolve(mode, os.getenv('EVENT_RUN',''))
    with open(os.environ['GITHUB_OUTPUT'],'a') as dest:
        print('run='+str(source or ''),file=dest)
