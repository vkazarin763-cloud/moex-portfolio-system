"""Read-only review of unverified Finam snapshots, without new Finam calls."""
import json, os, math
from pathlib import Path
from collections import Counter
import requests
from portfolio_engine.fundamentals.fundamental_review import review_with_fallback
def main():
    key=os.environ['SUPABASE_SERVICE_ROLE_KEY']
    headers={'apikey':key}
    if not key.startswith('sb_secret_'): headers['Authorization']='Bearer '+key
    response=requests.get('https://hbvyrznthzpstutcriuw.supabase.co/rest/v1/ls_finam_fundamental_snapshots',params={'source_run_id':'eq.50481153707','select':'ticker,as_of_date,metrics,verification_status','limit':300},headers=headers,timeout=30,allow_redirects=False)
    response.raise_for_status()
    rows=response.json()
    assert len(rows)==77 and len({r['ticker'] for r in rows})==77
    packets=[]
    for r in rows:
        t=r['ticker']; m=r['metrics']
        assert r['verification_status']=='unverified' and m['currency']=='RUB'
        facts=[]
        # Sector identity is not yet verified. No industrial leverage ratios or rankings.
        for k,label in [('net_income','Чистая прибыль'),('equity','Собственный капитал')]:
            v=m[k]
            assert type(v) in (int,float) and math.isfinite(v)
            if v!=0: facts.append(dict(id=t+'_'+k,category='positive' if v>0 else 'negative',metric=k,label=label,value=v,unit='RUB (provider reported)'))
        packets.append(dict(instrument=t,reporting_basis='unknown',review_status='unverified',extraction_method='Finam MCP snapshot',source_url='https://ai.finam.ru/',source_sha256=None,limitations=['Unverified provider snapshot '+r['as_of_date'],'Reporting period and sector not verified; no cross-sector comparisons, growth, valuation or trading conclusions.'],facts=facts))
    results=[]
    for i in range(0,len(packets),5):
        result=review_with_fallback(packets[i:i+5])
        results.append(result)
        print('FINAM_AI_BATCH',i,result['status'],result.get('provider'),flush=True)
        Path('finam_snapshot_review.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
    print('FINAM_AI_SUMMARY',json.dumps(dict(Counter(x['status'] for x in results))))
    assert all(x['status']=='reviewed' for x in results)
if __name__=='__main__': main()
