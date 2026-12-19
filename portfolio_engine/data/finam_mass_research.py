import os,json,math,urllib.request,urllib.error,time
from pathlib import Path
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
urllib.request.install_opener(urllib.request.build_opener(NoRedirect()))
BASE='https://hbvyrznthzpstutcriuw.supabase.co'
key=os.environ['SUPABASE_SERVICE_ROLE_KEY']
headers={'apikey':key,'Content-Type':'application/json'}
if not key.startswith('sb_secret_'): headers['Authorization']='Bearer '+key
def request(path,body=None,extra=None):
    req=urllib.request.Request(BASE+path,data=None if body is None else json.dumps(body).encode(),headers={**headers,**(extra or {})})
    with urllib.request.urlopen(req,timeout=100) as response:
        return json.load(response) if response.status!=201 else None
def refresh():
    result=request('/functions/v1/finam-oauth/refresh-research',dict(client_id=os.environ['FINAM_MCP_CLIENT_ID'],client_secret=os.environ['FINAM_MCP_CLIENT_SECRET'],force=False))
    assert result['status'] in ('refreshed','still_valid')
def main():
    inv=json.loads(Path('moex_listing_inventory.json').read_text())
    ids=[x['secid'] for x in inv['shares']]
    assert len(ids)==len(set(ids)) and 0<len(ids)<=1000
    date='2026-12-18'
    run=int(os.environ['GITHUB_RUN_ID'])
    fields=set('currency revenue net_income total_assets equity net_debt cfo fcf ebitda roe roa evebitda'.split())
    endpoint='/rest/v1/ls_finam_fundamental_snapshots'
    prior=request(endpoint+'?as_of_date=eq.'+date+'&select=ticker')
    done={x['ticker'] for x in prior}
    ids=[t for t in ids if t not in done]
    print('FINAM_RESUME',len(done),len(ids),flush=True)
    report=[]
    refresh()
    # Bounded diagnostic: compare a previously successful ticker with a missing one.
    for probe_date in (date,'2026-06-30'):
        probe=request('/functions/v1/finam-oauth/research-batch',dict(identifiers=['SBER','BSPB'],as_of_date=probe_date))
        for x in probe['results']:
            try:
                d=json.loads(x['result']['content'][0]['text'])
                err=d.get('error')
                # Only classify known public error concepts; never log raw provider text.
                s=json.dumps(err,ensure_ascii=False).lower()
                tags=[tag for tag,words in {
                    'quota':['quota','limit','лимит','429','too many','rate'],
                    'access':['access','permission','доступ','403','401','subscription','тариф'],
                    'not_found':['not found','не найден','404'],
                    'date':['date','дата','history','истори'],
                    'server':['500','503','internal','unavailable','недоступ']
                }.items() if any(w in s for w in words)]
                print('FINAM_PROBE',x['identifier'],probe_date,'error_present',err is not None,'tags',tags,'error_type',type(err).__name__,flush=True)
            except (KeyError,TypeError,ValueError,IndexError):
                print('FINAM_PROBE',x['identifier'],probe_date,'invalid_response',flush=True)
    return
    empty_streak=0
    for start in range(0,len(ids),10):
        group=ids[start:start+10]
        rows=[]
        try:
            batch=request('/functions/v1/finam-oauth/research-batch',dict(identifiers=group,as_of_date=date))
            assert sorted(x['identifier'] for x in batch['results'])==sorted(group)
        except (urllib.error.URLError,TimeoutError,ValueError,AssertionError,KeyError):
            report.extend(dict(ticker=t,status='batch_failed') for t in group)
            continue
        for x in batch['results']:
            t=x['identifier']
            try:
                if 'result' not in x:
                    print('FINAM_DIAGNOSTIC',t,'provider_call_failed',flush=True)
                    raise ValueError('provider_call_failed')
                if x['result'].get('isError'):
                    print('FINAM_DIAGNOSTIC',t,'mcp_error',flush=True)
                    raise ValueError('mcp_error')
                d=json.loads(x['result']['content'][0]['text'])
                if d.get('error') is not None:
                    print('FINAM_DIAGNOSTIC',t,'provider_data_error',flush=True)
                    raise ValueError('provider_data_error')
                if (d.get('security') or {}).get('slug')!='MOEX:'+t or d.get('as_of_date')!=date:
                    print('FINAM_DIAGNOSTIC',t,'identity_or_date_mismatch',flush=True)
                    raise ValueError('identity_or_date_mismatch')
                if d.get('error') is not None or d.get('unknown_metrics'):
                    print('FINAM_DIAGNOSTIC',t,'provider_data_error',flush=True)
                    raise ValueError('provider_data_error')
                m=d['metrics']
                if set(m)!=fields or m.get('currency')!='RUB':
                    print('FINAM_DIAGNOSTIC',t,'missing_fields_or_currency',flush=True)
                    raise ValueError('missing_fields_or_currency')
                assert all(type(v) in (int,float) and math.isfinite(v) for k,v in m.items() if k!='currency')
                rows.append(dict(ticker=t,as_of_date=date,source_run_id=run,metrics=m))
            except (AssertionError,KeyError,TypeError,ValueError,IndexError) as e:
                print('FINAM_VALIDATION_FAILURE',t,type(e).__name__,flush=True)
                report.append(dict(ticker=t,status='incomplete'))
        if rows:
            request(endpoint,rows,{'Prefer':'resolution=ignore-duplicates,return=minimal'})
            saved=request(endpoint+'?source_run_id=eq.'+str(run)+'&select=ticker,as_of_date,source_run_id,metrics,verification_status')
            assert all(dict(x,verification_status='unverified') in saved for x in rows)
            report.extend(dict(ticker=x['ticker'],status='saved') for x in rows)
        print('FINAM_MASS_PROGRESS',start+len(group),len(ids),len(rows),flush=True)
        Path('finam_mass_report.json').write_text(json.dumps(report,indent=2))
        empty_streak=0 if rows else empty_streak+1
        if empty_streak>=2:
            report.extend(dict(ticker=t,status='deferred') for t in ids[start+len(group):])
            Path('finam_mass_report.json').write_text(json.dumps(report,indent=2))
            print('FINAM_CIRCUIT_BREAKER',flush=True)
            break
        time.sleep(3)
    assert sorted(x['ticker'] for x in report)==sorted(ids)
    from collections import Counter
    print('FINAM_MASS_SUMMARY',json.dumps(dict(Counter(x['status'] for x in report))))
    assert not ids or any(x['status']=='saved' for x in report)
if __name__=='__main__': main()
