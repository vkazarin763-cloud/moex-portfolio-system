"""Research-only rolling historical cash bridges with paired exact source revisions.

Cash flow after reported purchases is not FCFF/future distributable cash.
Report scopes, leases, advance movements, and prior changes remain explicit.
"""
import argparse
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
import json
import re
from pathlib import Path
import subprocess
from concurrent.futures import ThreadPoolExecutor
from .fresh_primary_sources import page, units, get_raw, cells
from .held_cash_bridge import read_row
from .large_issuer_cash_debt import extract as extract_large
from ..cashflows.statements import normalized, unpack_pdf
CATALOG=Path(__file__).with_name('annual_cash_bridge_catalog.json')

def document_currency(s):
    c=s.get('currency','RUB')
    if c not in ('RUB','USD') or (c=='USD' and s['scale']!=6):raise ValueError('unsupported currency/scale')
    return c

def field_name(currency, prefix='fields'):
    if currency not in ('RUB','USD'):raise ValueError('unsupported currency')
    return f'{prefix}_{currency.lower()}_million'

def presentation_units(text,s):
    return units(text,s['scale']) if document_currency(s)=='RUB' else 'млн долл. сша' in normalized(text)[:800]


def extract(raw,s,data):
    if sha256(raw).hexdigest()!=s['raw_sha256']:raise ValueError('raw revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=s['pdf_sha256']:raise ValueError('PDF revision')
    if s.get('ocr_large'):
        if document_currency(s)!='RUB':raise ValueError('OCR currency mismatch')
        return extract_large(raw,s['ocr_large'],data)
    intro=normalized(' '.join(page(pdf,n) for n in s['identity_pages']))
    if not all(normalized(x) in intro for x in s['identity']):raise ValueError('identity or basis mismatch')
    pages={n:page(pdf,n) for n in {v[0] for v in s['fields'].values()}}
    for n,p in pages.items():
        if not presentation_units(p,s):
            if n not in s.get('continuation',[]) or 'продолжение' not in normalized(p)[:400] or not presentation_units(page(pdf,n-1),s):raise ValueError('units')
    result={}
    for k,loc in s['fields'].items():
        text=pages[loc[0]].replace('─','–')
        if s['ticker']=='SELG':
            # Printed prior annual cell has whitespace before closing parenthesis.
            text=re.sub(r'(?<=\d) +\)',')',text)
        if s['ticker']=='TRNFP' and k=='cfo':
            marker='от инвестиционной деятельности'
            if text.count(marker)!=1:raise ValueError('ambiguous operational cashflow section')
            text=text.split(marker,1)[0]
        if s['ticker']=='VSEH' and k=='payables_change':
            lines=text.splitlines()
            hits=[i for i in range(len(lines)-2)
                  if normalized(lines[i])=='торговая и прочая кредиторская'
                  and normalized(lines[i+1])=='задолженность и обязательства по'
                  and normalized(re.split(r'\s{2,}',lines[i+2].strip())[0])=='договорам']
            if len(hits)!=1:raise ValueError('working capital payable row')
            text='\n'.join((lines[hits[0]],lines[hits[0]+2]))
        if s['ticker']=='ENPG' and s['period']=='2025-12-31' and k=='financing_interest':
            if 'проценты уплаченные, в т.ч. зачет с поступлениями по процентной составляющей кросс-валютных процентных свопов' not in normalized(text):raise ValueError('interest swap row mismatch')
        if s.get('cell_rows'):
            result[k]=[v*D(10)**(s['scale']-6) for v in cells(text,dict(label=loc[-1],prior_line=loc[1] if len(loc)==3 else None,n=2,indices=[0,1],percentage_columns=False),s['scale'])]
        elif s.get('wide_columns'):
            # Annual Norilsk Nickel report prints 2025, 2024, 2023 in that
            # order; only the first two columns are the annual/current prior.
            n=s['wide_columns']
            if '2025' not in text[:600] or '2024' not in text[:600] or '2023' not in text[:600]:raise ValueError('annual column years')
            result[k]=[v*D(10)**(s['scale']-6) for v in cells(text,dict(label=loc[-1],prior_line=loc[1] if len(loc)==3 else None,n=n,indices=[0,1],percentage_columns=False),s['scale'])]
        else:
            if s['ticker']=='GMKN' and k=='cfo':
                lines=text.splitlines()
                from re import split
                hits=[i for i,l in enumerate(lines[:-1]) if normalized(l)==normalized(loc[1]) and normalized(split(r'\s{2,}',lines[i+1].strip())[0])==normalized(loc[2])]
                if len(hits)!=1:raise ValueError('ambiguous net CFO')
                text='\n'.join(lines[hits[0]:hits[0]+2])
            if s['ticker']=='AFLT' and k=='purchases':
                from re import split
                lines=text.splitlines()
                hits=[i for i,l in enumerate(lines[:-2]) if normalized(l)==normalized(loc[1]) and normalized(lines[i+1])=='пользования, нематериальных активов и' and normalized(split(r'\s{2,}',lines[i+2].strip())[0])==normalized(loc[2])]
                if len(hits)!=1:raise ValueError('airline cash purchase combined row')
                text=lines[hits[0]+2];loc=[loc[0],loc[2]]
            result[k]=read_row(text,loc,s['scale'])
    if any(v>0 for k in ('purchases','ppe','intangibles','exploration','interest_paid','lease_interest','lease_principal','financing_interest','financing_lease_interest','construction_principal','capitalized_interest','rnd','other_long_assets','creation_intangibles','acquisitions','guarantee_paid') if k in result for v in result[k]):raise ValueError('cash payment sign')
    return result

def source_check(s,state,cutoff):
    document_currency(s)
    if date.fromisoformat(s['reviewed'])>cutoff:raise ValueError('future review')
    period=date.fromisoformat(s['period'])
    if 'key' in s:
        v=state['progress'][s['key']]
        if (v['issuer'],v['ticker'],v['year'],v['months'])!=(s['issuer'],s['ticker'],period.year,period.month) or v['source']['url']!=s['url'] or v['source']['sha256']!=s['raw_sha256'] or v['pdf_sha256']!=s['pdf_sha256'] or v['approved'] is not False or v['eligible'] is not False or date.fromisoformat(v['source']['retrieved_at'][:10])>cutoff:raise ValueError('archive identity or revision')
    elif s.get('fresh_catalog_source'):
        # Exact already reviewed source revision: independent period/listing binding,
        # not a general bypass for arbitrary unarchived files.
        from .fresh_primary_sources import CATALOG as FRESH
        matches=[a for a in json.loads(FRESH.read_text()) if (a['issuer'],a['ticker'],a['period'])==(s['issuer'],s['ticker'],s['period'])]
        if len(matches)!=1:raise ValueError('fresh source identity')
        a=matches[0]
        if any(a[k]!=s[k] for k in ('url','raw_sha256','pdf_sha256','scale')) or a['currency']!=document_currency(s) or a['partial'] or date.fromisoformat(a['reviewed'])>cutoff or not date.fromisoformat(a['period'])<=date.fromisoformat(a['posted'])<=cutoff:raise ValueError('fresh source revision')
        # If a newer archive now contains this specific report, refuse conflicting revisions.
        existing=[x for x in state['progress'].values() if (x.get('issuer'),x.get('year'),x.get('months'))==(s['issuer'],period.year,period.month)]
        if existing and not any(x.get('source',{}).get('sha256')==s['raw_sha256'] and x.get('pdf_sha256')==s['pdf_sha256'] for x in existing):raise ValueError('conflicting archived revision')
    elif not s.get('direct_source'):raise ValueError('missing archive or direct issuer source')
    elif s.get('listing'):
        if not period<=date.fromisoformat(s['posted'])<=cutoff:raise ValueError('direct source publication date')
        existing=[x for x in state['progress'].values() if (x.get('issuer'),x.get('year'),x.get('months'))==(s['issuer'],period.year,period.month)]
        if existing and not any(x.get('source',{}).get('sha256')==s['raw_sha256'] and x.get('pdf_sha256')==s['pdf_sha256'] for x in existing):raise ValueError('conflicting archived revision')
    if period.month!=12:
        if not 0<=(cutoff-period).days<=210:raise ValueError('stale period')
        if any(v.get('issuer')==s['issuer'] and type(v.get('year')) is int and type(v.get('months')) is int and (v['year'],v['months'])>(period.year,period.month) for v in state['progress'].values()):raise ValueError('newer archive report')

def derived(fields):
    r=dict(fields)
    if 'purchases' not in r and 'ppe' in r and 'intangibles' in r:r['purchases']=[a+b+c for a,b,c in zip(r['ppe'],r['intangibles'],r.get('creation_intangibles',[D(0),D(0)]))]
    r['cfo_less_purchases']=[a+b for a,b in zip(r['cfo'],r['purchases'])]
    if 'financing_interest' in r:r['cfo_less_purchases_and_financing_interest']=[a+b for a,b in zip(r['cfo_less_purchases'],r['financing_interest'])]
    if 'acquisitions' in r:r['cfo_less_purchases_and_acquisitions']=[a+b for a,b in zip(r['cfo_less_purchases'],r['acquisitions'])]
    if 'capitalized_interest' in r:r['cfo_less_purchases_and_capitalized_interest']=[a+b for a,b in zip(r['cfo_less_purchases'],r['capitalized_interest'])]
    if 'rnd' in r and 'other_long_assets' in r:r['cfo_less_reported_purchases_rnd_other_assets']=[sum(v) for v in zip(r['cfo_less_purchases'],r['rnd'],r['other_long_assets'])]
    if 'lease_principal' in r:r['cfo_less_purchases_and_lease_principal']=[a+b for a,b in zip(r['cfo_less_purchases'],r['lease_principal'])]
    if 'exploration' in r:
        r['cfo_less_purchases_and_exploration']=[a+b for a,b in zip(r['cfo_less_purchases'],r['exploration'])]
        if 'lease_principal' in r:r['cfo_less_purchases_exploration_and_lease']=[a+b for a,b in zip(r['cfo_less_purchases_and_exploration'],r['lease_principal'])]
    if 'financing_interest' in r and 'lease_principal' in r:
        r['cfo_less_purchases_and_financing_payments']=[sum(v) for v in zip(r['cfo_less_purchases'],r['financing_interest'],r['lease_principal'],r.get('financing_lease_interest',[D(0),D(0)]))]
    if 'construction_principal' in r:r['cfo_less_purchases_and_construction_principal']=[a+b for a,b in zip(r['cfo_less_purchases'],r['construction_principal'])]
    if all(k in r for k in ('long_term_advances_received','short_term_advances_received')):
        r['cfo_less_purchases_ex_customer_advance_changes']=[a-b-c for a,b,c in zip(r['cfo_less_purchases'],r['long_term_advances_received'],r['short_term_advances_received'])]
    if {'inventory_change','receivables_change','payables_change'}<=r.keys():
        r['cfo_less_purchases_ex_three_working_capital_changes']=[a-b-c-d for a,b,c,d in zip(r['cfo_less_purchases'],r['inventory_change'],r['receivables_change'],r['payables_change'])]
    return r

def roll(annual,current,annual_currency='RUB',current_currency='RUB'):
    if annual_currency!=current_currency or annual_currency not in ('RUB','USD'):raise ValueError('cross-currency cash bridge')
    if not all('cfo' in f and ('purchases' in f or {'ppe','intangibles'}<=set(f)) for f in (annual,current)):raise ValueError('missing common cash rows')
    # Only common, identically defined explicitly selected rows.
    a=derived(annual);b=derived(current)
    return {k:a[k][0]+b[k][0]-b[k][1] for k in sorted(a.keys() & b.keys())}

def report(state,cutoff,data,local=None,cache=None,tickers=None):
    if cache:cache.mkdir(parents=True,exist_ok=True)
    catalog=json.loads(CATALOG.read_text())
    if tickers is not None:
        selected=set(tickers)
        if not selected or selected-{x['ticker'] for x in catalog}:raise ValueError('unknown annual issuer selection')
        catalog=[s for s in catalog if s['ticker'] in selected]
    def one(s):
        out={k:s[k] for k in ('ticker','issuer','period','url','raw_sha256','pdf_sha256','basis','id')}
        out.update(status='blocked',approved=False,eligible=False,valuation_packet_ready=False,currency=document_currency(s))
        try:
            source_check(s,state,cutoff)
            raw=(local/(s['id']+'.raw')).read_bytes() if local else get_raw(s,None,cache)
            out[field_name(out['currency'])]=extract(raw,s,data);out['status']='historical_primary_rows'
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
            if a['currency']!=b['currency']:
                r['blocker']='cross-currency cash bridge'
            else:
                currency=b['currency'];f=field_name(currency)
                r.update(issuer=b['issuer'],period=b['period'],basis=b['basis'],status='historical_cash_bridge_only',currency=currency)
                r[f]=derived(b[f]);r[field_name(currency,'ttm')]=roll(a[f],b[f],a['currency'],currency)
        issuers.append(r)
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),documents=docs,issuers=issuers,verified_valuations=0,limitations=['not normalized FCFF or distributable cash; cashflow scope only','no independently verified forecast, price or trade'])

def main():
    p=argparse.ArgumentParser()
    for k in ('state','data','output'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--cache',type=Path);p.add_argument('--local-archive-dir',type=Path);p.add_argument('--tickers',nargs='+')
    a=p.parse_args();r=report(json.loads(a.state.read_text()),a.as_of,a.data,a.local_archive_dir,a.cache,a.tickers)
    a.output.write_text(json.dumps(r,default=str,ensure_ascii=False,indent=2)+'\n')
    print('ANNUAL CASH BRIDGES',[(x['ticker'],x['period'],x['status'],x.get('blocker')) for x in r['documents']])
if __name__=='__main__':main()
