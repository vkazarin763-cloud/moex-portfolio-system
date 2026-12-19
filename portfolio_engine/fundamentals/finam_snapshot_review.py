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
    diagnostics=[]
    from collections import Counter
    for r in rows:
        t=r['ticker']; m=r['metrics']
        assert r['verification_status']=='unverified' and m['currency']=='RUB'
        facts=[]
        assert all(type(v) in (int,float) and math.isfinite(v) for k,v in m.items() if k!='currency')
        diagnostics.append(dict(ticker=t,as_of_date=r['as_of_date'],verification_status='unverified',metrics=m,flags=[k for k in ('net_income','equity','cfo','fcf') if m[k]<0],limitations=['Period and sector unverified; flags are descriptive only, not scores or trade signals.']))
        # Sector identity is not yet verified. No industrial leverage ratios or rankings.
        for k,label in [('net_income','Чистая прибыль'),('equity','Собственный капитал')]:
            v=m[k]
            assert type(v) in (int,float) and math.isfinite(v)
            if v!=0: facts.append(dict(id=t+'_'+k,category='positive' if v>0 else 'negative',metric=k,label=label,value=v,unit='RUB (provider reported)'))
        packets.append(dict(instrument=t,reporting_basis='unknown',review_status='unverified',extraction_method='Finam MCP snapshot',source_url='https://ai.finam.ru/',source_sha256=None,limitations=['Unverified provider snapshot '+r['as_of_date'],'Reporting period and sector not verified; no cross-sector comparisons, growth, valuation or trading conclusions.'],facts=facts))
    Path('finam_snapshot_review.json').write_text(json.dumps(dict(diagnostics=diagnostics,ai_batches=[]),ensure_ascii=False,indent=2))
    print('FINAM_LOCAL_SUMMARY',json.dumps(dict(count=len(diagnostics),negative_profit=sum('net_income' in x['flags'] for x in diagnostics),negative_equity=sum('equity' in x['flags'] for x in diagnostics),negative_cfo=sum('cfo' in x['flags'] for x in diagnostics),negative_fcf=sum('fcf' in x['flags'] for x in diagnostics))))
    # Keep raw provider ratios separate from any sector-specific interpretation.
    for item in diagnostics:
        m=item['metrics']
        item['provider_ratios']={k:m[k] for k in ('roe','roa','evebitda')}
        item['sector_status']='unverified'
        item['ranking_eligible']=False
    # Provisional ticker mapping, not independently verified issuer identity.
    sectors={
        'bank':'SBER SBERP VTBR BSPB CBOM SVCB MBNK DOMRF',
        'financial_mixed':'T SFIN AFKS',
        'insurance':'RENI',
        'oil_gas':'GAZP LKOH ROSN NVTK SNGS SNGSP TATN TATNP TRNFP',
        'metals_mining':'GMKN CHMF NLMK MAGN ALRS PLZL UGLD RUAL RASP VSMO',
        'power':'HYDR IRAO OGKB TGKN',
        'technology':'YDEX POSI SOFL VKCO',
        'telecom_mixed':'MTSS RTKM RTKMP',
        'retail':'X5 MGNT LENT',
        'fertilizer':'PHOR AKRN',
        'transport':'AFLT FLOT',
    }
    lookup={t:s for s,ts in sectors.items() for t in ts.split()}
    for item in diagnostics:
        item['sector_candidate']=lookup.get(item['ticker'],'unknown')
        item['sector_status']='provisional' if item['ticker'] in lookup else 'unverified'
        item['model_candidate']='financial_specific' if item['sector_candidate'] in ('bank','financial_mixed','insurance','telecom_mixed') else 'pending_sector_verification'
    print('FINAM_SECTOR_CANDIDATES',json.dumps(dict(Counter(x['sector_candidate'] for x in diagnostics)),sort_keys=True),flush=True)
    def ratio(a,b):
        if b<=0: return None
        v=a/b
        return round(v,4) if math.isfinite(v) else None
    industrial={'oil_gas','metals_mining','power','technology','retail','fertilizer','transport'}
    for item in diagnostics:
        m=item['metrics']; sector=item['sector_candidate']
        if sector in industrial:
            item['research_model']='nonfinancial_candidate'
            item['experimental_ratios']={
                'net_debt_to_ebitda':ratio(m['net_debt'],m['ebitda']),
                'net_debt_to_equity':ratio(m['net_debt'],m['equity']),
                'net_margin':ratio(m['net_income'],m['revenue']),
                'fcf_margin':ratio(m['fcf'],m['revenue'])}
        elif sector=='bank':
            item['research_model']='bank_candidate'
            item['experimental_ratios']={'book_equity_to_assets':ratio(m['equity'],m['total_assets'])}
            item['missing_model_inputs']=['regulatory_capital_adequacy','nonperforming_loans','net_interest_margin']
        else:
            item['research_model']='blocked_pending_sector_or_specialized_model'
            item['experimental_ratios']={}
        item['limitations'].append('Experimental ratios assume comparable provider units and periods, not verified. Book equity/assets is not regulatory capital adequacy.')
    print('FINAM_MODEL_COVERAGE',json.dumps(dict(Counter(x['research_model'] for x in diagnostics)),sort_keys=True),flush=True)
    groups=Counter(len(x['flags']) for x in diagnostics)
    print('FINAM_FLAG_DISTRIBUTION',json.dumps(dict(groups),sort_keys=True),flush=True)
    Path('finam_snapshot_review.json').write_text(json.dumps(dict(diagnostics=diagnostics,ai_batches=[]),ensure_ascii=False,indent=2))
    results=[]
    # AI quota is currently unreliable; preserve deterministic output without spending more calls.
    for i in range(0,0,5):
        result=review_with_fallback(packets[i:i+5])
        results.append(result)
        print('FINAM_AI_BATCH',i,result['status'],result.get('provider'),flush=True)
        Path('finam_snapshot_review.json').write_text(json.dumps(dict(diagnostics=diagnostics,ai_batches=results),ensure_ascii=False,indent=2))
        if result['status']!='reviewed':
            print('FINAM_AI_DEFERRED',len(packets)-i,flush=True)
            break
        import time
        time.sleep(15)
    print('FINAM_AI_SUMMARY',json.dumps(dict(Counter(x['status'] for x in results))))
    print('FINAM_AI_COVERAGE',sum(len(x.get('reviews',[])) for x in results),len(packets))
if __name__=='__main__': main()
