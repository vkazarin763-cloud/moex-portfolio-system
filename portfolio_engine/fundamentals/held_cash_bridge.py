"""Reconcile selected held corporate issuers from exact primary cash-flow statements.
Historical diagnostic only; does not approve any valuation or change a position.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from collections import defaultdict
from .fresh_primary_sources import page, number, units, identity_check, get_raw
from ..cashflows.statements import unpack_pdf, normalized

CATALOG=Path(__file__).with_name('held_cash_bridge_catalog_2026_12_25.json')

def read_row(text, locator, scale):
    _, first, *second=locator
    lines=text.splitlines()
    matches=[]
    for i,line in enumerate(lines):
        parts=re.split(r'\s{2,}',line.strip())
        if not parts or normalized(parts[0])!=normalized(first):continue
        region=[line]
        if second:
            if i+1>=len(lines):raise ValueError('missing continuation')
            nxt=lines[i+1]; p=re.split(r'\s{2,}',nxt.strip())
            if normalized(p[0])==normalized(second[0]):region.append(nxt)
            elif i+2<len(lines) and normalized(lines[i+2])==normalized(second[0]) and len(parts)==1:
                region.extend(lines[i+1:i+3])
            else:raise ValueError('wrong continuation '+first)
        vals=[]
        for ln in region:
            p=re.split(r'\s{2,}',ln.strip())
            for cell in p:
                try:vals.append(number(cell,scale))
                except ValueError:pass
        if len(vals)==3 and D(0)<vals[0]<D(100):
            vals=vals[1:]
        if len(vals)!=2:raise ValueError('wrong numeric width '+first)
        matches.append(vals)
    if len(matches)!=1:raise ValueError('missing/ambiguous row '+first)
    return [v*D(10)**(scale-6) for v in matches[0]]  # all output RUB million

def extract(raw,s):
    if sha256(raw).hexdigest()!=s['raw_sha256']:raise ValueError('archive hash')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=s['pdf_sha256']:raise ValueError('PDF hash')
    intro=subprocess.run(['pdftotext','-layout','-f','1','-l','14','-','-'],input=pdf,capture_output=True,check=True,timeout=18).stdout.decode()
    identity_check(intro,s)
    pages={n:page(pdf,n) for n in {v[0] for v in s['fields'].values()}}
    for n,p in pages.items():
        if not units(p,s['scale']):raise ValueError('units on page '+str(n))
    out={k:read_row(pages[loc[0]],loc,s['scale']) for k,loc in s['fields'].items()}
    for k in ('ppe','intangibles','purchases','acquisitions','interest_paid','lease_interest','dividends'):
        if k in out and any(v>0 for v in out[k]):raise ValueError('negative payment expected')
    if 'group_equity' in out and any(x!=y+z for x,y,z in zip(out['group_equity'],out['owner_equity'],out['minority_equity'])):raise ValueError('equity bridge')
    return out

def bridge(fields):
    r=dict(fields)
    r['cash_purchases']=r['purchases'] if 'purchases' in r else [a+b for a,b in zip(r['ppe'],r['intangibles'])]
    r['cfo_less_purchases']=[a+b for a,b in zip(r['cfo'],r['cash_purchases'])]
    if 'acquisitions' in r:r['cfo_less_purchases_and_acquisitions']=[a+b for a,b in zip(r['cfo_less_purchases'],r['acquisitions'])]
    if 'long_debt' in r:
        r['borrowings_less_cash']=[a+b-c for a,b,c in zip(r['long_debt'],r['short_debt'],r['cash'])]
        r['borrowings_leases_less_cash']=[a+b+c for a,b,c in zip(r['borrowings_less_cash'],r['long_lease'],r['short_lease'])]
    return r

def report(state,cutoff,local=None,cache=None):
    catalog=json.loads(CATALOG.read_text())
    if cache:cache.mkdir(parents=True,exist_ok=True)
    def one(s):
        out={k:s[k] for k in ('id','ticker','issuer','period','url','raw_sha256','pdf_sha256')}
        out.update(status='blocked',approved=False,eligible=False,valuation_packet_ready=False)
        try:
            a=state['progress'][s['key']]
            if a['issuer']!=s['issuer'] or a['ticker']!=s['ticker'] or a['source']['sha256']!=s['raw_sha256'] or a['pdf_sha256']!=s['pdf_sha256'] or a['source']['url']!=s['url'] or a['approved'] is not False or a['eligible'] is not False:raise ValueError('archive identity/revision')
            if (a['year'],a['months'])!=tuple(map(int,s['period'][:7].split('-'))):raise ValueError('archive period mismatch')
            if date.fromisoformat(a['source']['retrieved_at'][:10])>cutoff or cutoff<date(2026,12,25):raise ValueError('future evidence')
            if s['period']!='2025-12-31':
                if not 0<=(cutoff-date.fromisoformat(s['period'])).days<=210:raise ValueError('stale period')
                if any(r['issuer']==s['issuer'] and (r['year'],r['months'])>tuple(map(int,s['period'][:7].split('-'))) for r in state['progress'].values()):raise ValueError('newer archive period')
            raw=(local/(s['id']+'.raw')).read_bytes() if local else get_raw(s,None,cache)
            out['fields_rub_million']=bridge(extract(raw,s));out['status']='historical_primary_rows'
        except (ValueError,TypeError,KeyError,OSError,ArithmeticError,subprocess.SubprocessError) as e:out['blocker']=str(e)[:160]
        return out
    with ThreadPoolExecutor(max_workers=3) as pool: docs=list(pool.map(one,catalog))
    groups=defaultdict(list)
    for d in docs:groups[d['ticker']].append(d)
    issuers=[]
    for ticker,ds in groups.items():
        good=[d for d in ds if d['status']=='historical_primary_rows']
        current=next((d for d in good if d['period']!='2025-12-31'),None)
        annual=next((d for d in good if d['period']=='2025-12-31'),None)
        row=dict(ticker=ticker,issuer=ds[0]['issuer'],status='blocked',approved=False,eligible=False,valuation_packet_ready=False)
        if current:
            row.update(status='historical_interim_only',period=current['period'],fields_rub_million=current['fields_rub_million'])
            if annual and current['period']=='2026-06-30':
                a=annual['fields_rub_million']; b=current['fields_rub_million']
                rows=('cfo','cash_purchases','cfo_less_purchases','acquisitions','cfo_less_purchases_and_acquisitions','profit','interest_paid','revenue','owner_profit','dividends')
                row.update(status='historical_ttm_cash_bridge',ttm_rub_million={k:a[k][0]+b[k][0]-b[k][1] for k in rows if k in a and k in b})
        row['limitations']={'GCHE':['CFO includes paid interest; fair value changes of crops and livestock; acquisition effects and leverage still require review'],
          'MDMG':['CFO excludes financing interest; acquisitions separately subtracted; scope changes from acquisitions make TTM non-normalized'],
          'MSNG':['nine-month comparison marked restated; no annual bridge; interest received in investing'],
          'MSRS':['nine-month only; received long-term advances materially support CFO; not recurring cash flow forecast']}[ticker]
        issuers.append(row)
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),currency='RUB',unit='million',documents=docs,issuers=issuers,verified_valuations=0,limitations=['historical CFO minus cash purchase rows, not distributable FCF or FCFF','not independent perimeter verification; no valuation or order'])
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--state',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cache',type=Path)
    a=p.parse_args();r=report(json.loads(a.state.read_text()),a.as_of,a.local_archive_dir,a.cache)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,default=str)+'\n')
    print('HELD CASH BRIDGE',[(d['ticker'],d['period'],d['status'],d.get('blocker')) for d in r['documents']])
if __name__=='__main__':main()
