"""Research-only rolling historical cash bridges with paired exact source revisions.

Cash flow after reported purchases is not FCFF/future distributable cash.
Report scopes, leases, advance movements, and prior changes remain explicit.
"""
import argparse
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from concurrent.futures import ThreadPoolExecutor
from .fresh_primary_sources import page, units, get_raw
from .held_cash_bridge import read_row
from .large_issuer_cash_debt import extract as extract_large
from ..cashflows.statements import normalized, unpack_pdf
CATALOG=Path(__file__).with_name('annual_cash_bridge_catalog.json')

def extract(raw,s,data):
    if sha256(raw).hexdigest()!=s['raw_sha256']:raise ValueError('raw revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=s['pdf_sha256']:raise ValueError('PDF revision')
    if s.get('ocr_large'):
        return extract_large(raw,s['ocr_large'],data)
    intro=normalized(' '.join(page(pdf,n) for n in s['identity_pages']))
    if not all(normalized(x) in intro for x in s['identity']):raise ValueError('identity or basis mismatch')
    pages={n:page(pdf,n) for n in {v[0] for v in s['fields'].values()}}
    for n,p in pages.items():
        if not units(p,s['scale']):
            if n not in s.get('continuation',[]) or 'продолжение' not in normalized(p)[:400] or not units(page(pdf,n-1),s['scale']):raise ValueError('units')
    result={}
    for k,loc in s['fields'].items():
        text=pages[loc[0]]
        if s['ticker']=='TRNFP' and k=='cfo':
            marker='от инвестиционной деятельности'
            if text.count(marker)!=1:raise ValueError('ambiguous operational cashflow section')
            text=text.split(marker,1)[0]
        result[k]=read_row(text,loc,s['scale'])
    if any(v>0 for k in ('purchases','interest_paid','lease_interest','lease_principal') if k in result for v in result[k]):raise ValueError('cash payment sign')
    return result

def source_check(s,state,cutoff):
    if date.fromisoformat(s['reviewed'])>cutoff:raise ValueError('future review')
    period=date.fromisoformat(s['period'])
    if 'key' in s:
        v=state['progress'][s['key']]
        if (v['issuer'],v['ticker'],v['year'],v['months'])!=(s['issuer'],s['ticker'],period.year,period.month) or v['source']['url']!=s['url'] or v['source']['sha256']!=s['raw_sha256'] or v['pdf_sha256']!=s['pdf_sha256'] or v['approved'] is not False or v['eligible'] is not False or date.fromisoformat(v['source']['retrieved_at'][:10])>cutoff:raise ValueError('archive identity or revision')
    elif not s.get('direct_source'):raise ValueError('missing archive or direct issuer source')
    if period.month!=12:
        if not 0<=(cutoff-period).days<=210:raise ValueError('stale period')
        if any(v['issuer']==s['issuer'] and (v['year'],v['months'])>(period.year,period.month) for v in state['progress'].values()):raise ValueError('newer archive report')

def derived(fields):
    r=dict(fields)
    r['cfo_less_purchases']=[a+b for a,b in zip(r['cfo'],r['purchases'])]
    if 'lease_principal' in r:r['cfo_less_purchases_and_lease_principal']=[a+b for a,b in zip(r['cfo_less_purchases'],r['lease_principal'])]
    if all(k in r for k in ('long_term_advances_received','short_term_advances_received')):
        r['cfo_less_purchases_ex_customer_advance_changes']=[a-b-c for a,b,c in zip(r['cfo_less_purchases'],r['long_term_advances_received'],r['short_term_advances_received'])]
    return r

def roll(annual,current):
    if not all(k in annual and k in current for k in ('cfo','purchases')):raise ValueError('missing common cash rows')
    # Only common, identically defined explicitly selected rows.
    a=derived(annual);b=derived(current)
    return {k:a[k][0]+b[k][0]-b[k][1] for k in sorted(a.keys() & b.keys())}

def report(state,cutoff,data,local=None,cache=None):
    if cache:cache.mkdir(parents=True,exist_ok=True)
    catalog=json.loads(CATALOG.read_text())
    def one(s):
        out={k:s[k] for k in ('ticker','issuer','period','url','raw_sha256','pdf_sha256','basis','id')}
        out.update(status='blocked',approved=False,eligible=False,valuation_packet_ready=False)
        try:
            source_check(s,state,cutoff)
            raw=(local/(s['id']+'.raw')).read_bytes() if local else get_raw(s,None,cache)
            out['fields_rub_million']=extract(raw,s,data);out['status']='historical_primary_rows'
        except (ValueError,TypeError,KeyError,OSError,ArithmeticError,subprocess.SubprocessError,RuntimeError) as e:out['blocker']=str(e)[:160]
        return out
    with ThreadPoolExecutor(max_workers=3) as pool: docs=list(pool.map(one,catalog))
    issuers=[]
    for ticker in sorted({s['ticker'] for s in catalog}):
        rows=[d for d in docs if d['ticker']==ticker and d['status']!='blocked']
        spec=next(s for s in catalog if s['ticker']==ticker and s['period']!='2025-12-31')
        r=dict(ticker=ticker,status='blocked',approved=False,eligible=False,valuation_packet_ready=False,limitations=spec['limitations'])
        a=next((x for x in rows if x['period']=='2025-12-31'),None);b=next((x for x in rows if x['period']!='2025-12-31'),None)
        if a and b:
            r.update(issuer=b['issuer'],period=b['period'],basis=b['basis'],status='historical_cash_bridge_only',
                     fields_rub_million=derived(b['fields_rub_million']),ttm_rub_million=roll(a['fields_rub_million'],b['fields_rub_million']))
        issuers.append(r)
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),documents=docs,issuers=issuers,verified_valuations=0,limitations=['not normalized FCFF or distributable cash; cashflow scope only','no independently verified forecast, price or trade'])

def main():
    p=argparse.ArgumentParser()
    for k in ('state','data','output'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--cache',type=Path);p.add_argument('--local-archive-dir',type=Path)
    a=p.parse_args();r=report(json.loads(a.state.read_text()),a.as_of,a.data,a.local_archive_dir,a.cache)
    a.output.write_text(json.dumps(r,default=str,ensure_ascii=False,indent=2)+'\n')
    print('ANNUAL CASH BRIDGES',[(x['ticker'],x['period'],x['status'],x.get('blocker')) for x in r['documents']])
if __name__=='__main__':main()
