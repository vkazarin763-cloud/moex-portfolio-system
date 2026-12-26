"""Convert verified CI artifact into immutable compact review + data-only manifest.
Run outside VPS. Verify run/commit from GitHub before invoking. Never promotes
historical results to verified edge, and performs no broker actions.
"""
import argparse,hashlib,json
from pathlib import Path
from .registry import Hypothesis,register
from .triage import verdict

ARCHIVE_SHA='49432023e800e050cc1467f3983e6b44349d059d5dad7d952759249bcfe30ff4'

def review(raw,proposals,commit,run_id):
    r=json.loads(raw);digest=hashlib.sha256(raw).hexdigest()
    if r.get('archive_sha256')!=ARCHIVE_SHA or r.get('trade_enabled') is not False or r.get('research_only') is not True:raise ValueError('unexpected artifact')
    if len(commit)!=40 or any(c not in 'abcdef0123456789' for c in commit) or not str(run_id).isdigit():raise ValueError('invalid run provenance')
    expected={x['id']:x for x in register(proposals,'2000-01-01T00:00:00Z')}; seen=set();rows=[];candidates=[]
    for x in r['runs']:
        h=Hypothesis(**x['rules']);id=h.id
        if id!=x['id'] or id in seen or id not in expected or json.dumps(h.rule_dict(),sort_keys=True)!=json.dumps(expected[id]['rules'],sort_keys=True):raise ValueError('artifact hypothesis mismatch')
        seen.add(id); decision=verdict(x['results'],r['controls']['full'])
        if decision!=x['triage'] or x.get('trade_enabled') is not False:raise ValueError('artifact triage mismatch')
        rows.append({'id':id,'rules':h.rule_dict(),'registered_at':x['registered_at'],'triage':decision,'full':x['results']['full'],'annual_30bp':{k:v[1] for k,v in x['results'].items() if k!='full'}})
        if decision['status']=='FORWARD_DATA_COLLECTION_CANDIDATE':
            candidates.append({'id':id,'rules':h.rule_dict(),'registered_at':x['registered_at'],'triage':decision['status'],'verified_edge':False,'evidence_sha256':digest})
    if seen!=set(expected):raise ValueError('artifact incomplete')
    return {'schema':1,'research_only':True,'trade_enabled':False,'run_id':str(run_id),'commit':commit,'archive_sha256':ARCHIVE_SHA,'evidence_sha256':digest,'rows':rows},candidates

def main():
    p=argparse.ArgumentParser();p.add_argument('--artifact',type=Path,required=True);p.add_argument('--batch',type=Path,required=True);p.add_argument('--commit',required=True);p.add_argument('--run-id',required=True);p.add_argument('--out',type=Path,required=True);args=p.parse_args()
    result,candidates=review(args.artifact.read_bytes(),json.loads(args.batch.read_text()),args.commit,args.run_id)
    result['forward_candidates']=candidates
    with args.out.open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
if __name__=='__main__': main()
