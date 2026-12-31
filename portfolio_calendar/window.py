"""One reviewed TQBR window. GitHub metadata reads only, no artifact bodies."""
from datetime import datetime, time
from zoneinfo import ZoneInfo
import json
import os
import subprocess
import sys

REPO = 'vkazarin763-cloud/moex-portfolio-system'
MSK = ZoneInfo('Europe/Moscow')
MARK = 'calendar-no-ledger-v1'


def classify(clock):
    if clock.tzinfo is None:
        return 'UNKNOWN'
    local = clock.astimezone(MSK)
    day = local.date().isoformat()
    if '2026-12-31' <= day <= '2027-01-03':
        return 'CLOSED'
    if day != '2027-01-04':
        return 'UNKNOWN'
    # Conservative start window; avoid auctions and allow 35 minutes plus slack.
    return 'OPEN' if time(10, 5) <= local.time() < time(18, 10) else 'OUTSIDE_WINDOW'


def api(path):
    return json.loads(subprocess.check_output(
        ['gh', 'api', 'repos/'+REPO+'/actions/'+path], timeout=15))


def page(obj, key):
    if obj['total_count'] != len(obj[key]):
        raise ValueError('incomplete metadata')
    return obj[key]


def inspect(run, ocr=False):
    if type(run) is not int or run <= 0:
        raise ValueError('invalid run')
    path = 'runs/'+str(run)
    meta = api(path)
    wf = 'portfolio-filing-ocr.yml' if ocr else 'portfolio-readiness.yml'
    if not (meta['id'] == run and meta['head_branch'] == 'main'
            and meta['head_repository']['full_name'] == REPO
            and meta['path'] == '.github/workflows/'+wf and meta['conclusion'] == 'success'):
        raise ValueError('untrusted source')
    name = 'portfolio-filing-diagnostics' if ocr else 'linked-readiness'
    items = [a for a in page(api(path+'/artifacts?per_page=100'),'artifacts') if a['name']==name]
    if len(items)==1 and items[0]['expired'] is False:
        return run
    if items:
        raise ValueError('expired or ambiguous archive')
    jobs = page(api(path+'/attempts/'+str(meta['run_attempt'])+'/jobs?per_page=100'),'jobs')
    marker, skipped = skip_jobs(jobs, ocr)
    if marker and skipped and meta['run_attempt']==1:
        return None
    raise ValueError('missing archive without proven calendar skip')


def skip_jobs(jobs, ocr=False):
    marker = any(j['name']=='calendar_gate' and j['conclusion']=='success'
                 and any(s['name']==MARK and s['conclusion']=='success' for s in j['steps'])
                 for j in jobs)
    skipped = any(j['name']==('ocr' if ocr else 'linked') and j['conclusion']=='skipped'
                  for j in jobs)
    return marker, skipped


def latest(restore=False, ocr=False):
    wf = 'portfolio-filing-ocr.yml' if ocr else 'portfolio-readiness.yml'
    runs = api('workflows/'+wf+'/runs?branch=main&status=success&per_page=50')['workflow_runs']
    for r in sorted(runs,key=lambda r:r['run_number'],reverse=True):
        source = inspect(r['id'],ocr)
        if source or not restore:
            return source
    raise ValueError('no recoverable history')


def outputs(mode, clock, event_id=''):
    if mode == 'recheck':
        if classify(clock) != 'OPEN':
            raise SystemExit('calendar window expired before linked start')
        return {}
    if mode == 'clock':
        reason = classify(clock)
        return dict(reason=reason, ready='yes' if reason=='OPEN' else 'no')
    if mode == 'ocr_history':
        return dict(prior=latest(restore=True, ocr=True))
    if mode == 'restore':
        return dict(prior=latest(restore=True))
    if mode not in ('ocr','publish','notify'):
        raise ValueError('mode')
    source = inspect(int(event_id)) if event_id else latest()
    return dict(ready='yes' if source else 'no', source=source or '')


if __name__ == '__main__':
    result = outputs(sys.argv[1], datetime.now(MSK), os.getenv('EVENT_RUN',''))
    print(json.dumps(result))
    if 'GITHUB_OUTPUT' in os.environ:
        with open(os.environ['GITHUB_OUTPUT'],'a') as dest:
            for k,v in result.items():
                print(k+'='+str(v),file=dest)
