"""Read-only public market snapshot extracted from successful standalone workflow."""

import json,os
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
import requests
from portfolio_engine.execution.finam_readonly import FinamReadOnlyClient
os.environ['REQUESTS_CA_BUNDLE']='/etc/ssl/certs/ca-certificates.crt'
client=FinamReadOnlyClient.from_env()
session=client.authenticate()
rows=[]
from urllib.parse import quote as urlquote
from portfolio_engine.data.moex_iss import MoexISSClient,_rows
tickers=('MTSS','NVTK','PHOR','PLZL','YDEX','SBER','SBERP','X5','GMKN')
wanted={t+'@MISX' for t in tickers}
account=os.getenv('FINAM_ACCOUNT_ID','').strip()
if account not in session.account_ids:
    account=session.account_ids[0] if len(session.account_ids)==1 else None
def read_finam(path,params=None):
    try:
        resp=requests.get('https://api.finam.ru'+path,params=params,headers={'Authorization':'Bearer '+session.access_token},timeout=25,allow_redirects=False)
        status=resp.status_code
        if status!=200: return status,None
        payload=resp.json()
        if not isinstance(payload,dict): return 'unexpected_shape',None
        return status,payload
    except (requests.RequestException,ValueError) as exc:
        return type(exc).__name__,None
details={}
if account:
    for symbol in sorted(wanted):
        status,payload=read_finam('/v1/assets/'+urlquote(symbol,safe=''),{'account_id':account})
        print('MARKET_DETAIL_STATUS',symbol,status)
        if payload and str(payload.get('ticker',''))+'@'+str(payload.get('mic',''))==symbol and payload.get('isin'):
            details[symbol]=payload
else:
    print('MARKET_DETAIL_STATUS','no_unique_authorized_account')
catalog={}
if wanted-set(details):
    cursor=''
    seen=set()
    for page in range(30):
        status,payload=read_finam('/v1/assets/all',{'only_active':'true','cursor':cursor})
        print('MARKET_CATALOG_PAGE',page,status)
        if not payload or not isinstance(payload.get('assets'),list): break
        for item in payload['assets']:
            if item.get('symbol') in wanted and item.get('isin') and not item.get('is_archived'):
                key=item['symbol']
                if key in catalog and catalog[key]['isin']!=item['isin']: raise ValueError('Conflicting catalog ISIN')
                catalog[key]=item
        if wanted<=set(catalog)|set(details): break
        cursor=str(payload.get('next_cursor') or '')
        if not cursor or cursor=='0' or cursor in seen: break
        seen.add(cursor)
moex=MoexISSClient(timeout=12)
moex_available=True
inventory_error=None
individual_requests=0
try:
    table=moex._get('engines/stock/markets/shares/securities.json',{'iss.only':'securities','primary_board':1})
    inventory=[{k.upper():v for k,v in x.items()} for x in _rows(table,'securities')]
    print('MARKET_MOEX_INVENTORY',len(inventory))
except Exception as exc:
    inventory_error=type(exc).__name__
    print('MARKET_MOEX_INVENTORY_ERROR',inventory_error,str(exc)[:240])
    inventory=[]
    moex_available=False
def positive(v):
    if isinstance(v,dict): v=v.get('value')
    d=Decimal(str(v))
    if not d.is_finite() or d<=0: raise ValueError('Nonpositive value')
    return str(d)
for ticker in tickers:
    symbol=ticker+'@MISX'
    row={'ticker':ticker,'issuer':'SBER' if ticker=='SBERP' else ticker,'symbol':symbol,'errors':[]}
    try:
        q=client._request('GET','/v1/instruments/'+symbol+'/quotes/latest',token=session.access_token)
        quote=q['quote']
        if q['symbol']!=symbol or quote.get('symbol',symbol)!=symbol: raise ValueError('Quote identity mismatch')
        ts=datetime.fromisoformat(quote['timestamp'])
        now=datetime.now(timezone.utc)
        if ts.tzinfo is None or ts>now: raise ValueError('Quote timestamp invalid')
        row['quote']={'last':positive(quote['last']),'timestamp':ts.isoformat(),'observed_at':now.isoformat(),'age_seconds':int((now-ts).total_seconds()),'is_data_snapshot':quote.get('is_data_snapshot'),'kind':'last_trade_not_close'}
        row['quote_status']='recent_at_collection' if row['quote']['age_seconds']<=300 else 'older_last_trade'
    except Exception as exc:
        row['quote_status']='unavailable'
        row['errors'].append({'stage':'quote','type':type(exc).__name__})
    try:
        asset=details.get(symbol) or catalog.get(symbol)
        if not asset or asset.get('ticker')!=ticker or asset.get('mic')!='MISX' or not asset.get('isin'): raise ValueError('Asset identity unconfirmed')
        row['asset']={k:asset.get(k) for k in ('ticker','mic','isin','type','name','quote_currency','lot_size','board')}
        row['asset']['source']='Finam GetAsset' if symbol in details else 'Finam AllAssets'
    except Exception as exc:
        row['errors'].append({'stage':'asset','type':type(exc).__name__})
    try:
        if not moex_available:
            raise RuntimeError('MOEX inventory unavailable; per-class requests suppressed')
        matches=[v for v in inventory if v.get('SECID')==ticker and str(v.get('SECTYPE')) in ('1','2')]
        if len(matches)==1 and matches[0].get('ISSUESIZE') is not None:
            m=matches[0]
            url='https://iss.moex.com/iss/engines/stock/markets/shares/securities.json?primary_board=1'
        else:
            path='engines/stock/markets/shares/boards/TQBR/securities/'+ticker+'.json'
            if individual_requests>=2: raise RuntimeError('Bounded per-class request budget exhausted')
            individual_requests+=1
            try:
                raw=moex._get(path,{'iss.only':'securities'})
            except Exception as exc:
                moex_available=False
                print('MARKET_MOEX_FALLBACK_ERROR',ticker,type(exc).__name__,str(exc)[:240])
                raise
            vals=[{k.upper():v for k,v in v.items()} for v in _rows(raw,'securities')]
            print('MARKET_MOEX_SCHEMA',ticker,raw['securities']['columns'],'ROWS',len(vals))
            matches=[v for v in vals if v.get('SECID')==ticker and v.get('BOARDID')=='TQBR']
            if len(matches)!=1: raise ValueError('Share class identity mismatch')
            m=matches[0]
            url='https://iss.moex.com/iss/'+path
        size=positive(m.get('ISSUESIZE'))
        if Decimal(size)%1 or not m.get('ISIN'): raise ValueError('Invalid share class metadata')
        row['share_class']={k:m.get(k) for k in ('SECID','BOARDID','ISIN','CURRENCYID','LOTSIZE','SECTYPE')}
        row['share_class'].update(ISSUESIZE=size,source_url=url,observed_at=datetime.now(timezone.utc).isoformat(),meaning='issued shares of listed class, not verified total outstanding shares')
        row['share_class']['finam_isin_confirmed']=bool(row.get('asset',{}).get('isin')==m['ISIN'])
        if not row['share_class']['finam_isin_confirmed']: raise ValueError('Cross-source ISIN not verified')
        expected_type='2' if ticker=='SBERP' else '1'
        if str(m.get('SECTYPE'))!=expected_type or row['asset'].get('quote_currency')!='RUB' or m.get('CURRENCYID') not in ('SUR','RUB') or row['asset'].get('type')!='EQUITIES' or row['asset'].get('board')!=m.get('BOARDID'): raise ValueError('Class or currency mismatch')
        row['share_class_status']='verified_at_collection'
    except Exception as exc:
        row['share_class_status']='unverified_at_collection'
        row['errors'].append({'stage':'moex_share_class','type':type(exc).__name__,'reason':str(exc)[:240]})
    rows.append(row)
    print('MARKET_ROW',json.dumps(row,ensure_ascii=False))
Path('issuer_market_snapshot.json').write_text(json.dumps({'research_only':True,'trading_enabled':False,'rows':rows,'moex_inventory_error':inventory_error,'moex_individual_requests':individual_requests},ensure_ascii=False,indent=2))
print('MARKET_COVERAGE',sum('quote' in r for r in rows),sum('asset' in r for r in rows),sum(r.get('share_class',{}).get('finam_isin_confirmed',False) for r in rows))
if any(r['errors'] for r in rows): raise RuntimeError('Partial market snapshot')
