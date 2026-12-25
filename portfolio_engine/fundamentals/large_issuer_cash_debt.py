"""Research-only native/dual OCR historical cash and borrowing bridge, not FCFF."""
import argparse
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from .fresh_primary_sources import page, units, identity_check, get_raw
from .held_cash_bridge import read_row
from .grid_valuation_inputs import ordered, string
from ..cashflows.ocr_cashflow_review import read_page, MODEL_SHA, parse_amount_tokens
from ..cashflows.statements import normalized, unpack_pdf

CATALOG=Path(__file__).with_name('large_issuer_cash_debt_catalog.json')

def ocr_rows(tsv,sp,locator):
    w,h,rows=ordered(tsv)
    head=string(x for r in rows for x in r if x['y']<h*.20)
    if sp['identity'] not in head or 'консолидированн' not in head or not units(head,sp['scale']):raise ValueError('OCR identity/currency')
    yr=int(sp['period'][:4]);month=sp['period'][5:7]
    ending={'12':'31 декабря','09':'30 сентября'}[month]
    if ending not in head or str(yr) not in head or str(yr-1) not in head:raise ValueError('OCR dates')
    if locator['kind']=='flow' and not re.search(r'отчет о движении денежных средств',head):raise ValueError('OCR cashflow header')
    if locator['kind']=='balance' and ('бухгалтерский баланс' not in head or '31 декабря' not in head):raise ValueError('OCR balance header')
    left,split=locator['left'],locator['split']
    hdr=[v for r in rows for v in r if v['y']<h*.20 and v['text'] in (str(yr),str(yr-1)) and v['x']>=w*left]
    if not (any(v['text']==str(yr) and v['x']<w*split for v in hdr) and any(v['text']==str(yr-1) and v['x']>=w*split for v in hdr)):raise ValueError('OCR column order')
    result=defaultdict(list);parsed=[]
    for r in rows:
        # Keep all words of long wrapped labels. Numeric words in bounded columns
        # are the only tokens allowed to constitute a value.
        nums=[v for v in r if v['x']>=w*left and re.fullmatch(r'[()\d]+',v['text'])]
        label=string(v for v in r if v not in nums)
        label=re.sub(r'^\s*(?:\d{1,2}(?:[, ]+\d{1,2})*\s+)?[\s\-—\'’]*','',label).strip(' .:|')
        vals=None
        if nums:
            try:vals=[parse_amount_tokens([v for v in nums if v['x']<w*split]),parse_amount_tokens([v for v in nums if v['x']>=w*split])]
            except ValueError:pass
        parsed.append((label,vals))
    for i,(l,v) in enumerate(parsed):
        for chunk in ([parsed[i]],parsed[i:i+2] if i+1<len(parsed) else []):
            if not chunk or (len(chunk)>1 and not all(x[0] for x in chunk)):continue
            label=' '.join(x[0] for x in chunk)
            for key,expected in locator['rows'].items():
                if label!=expected:continue
                vv=[x[1] for x in chunk if x[1] is not None]
                result[key].append(vv[0] if len(vv)==1 else None)
    if any(len(v)!=1 or v[0] is None for v in result.values()):raise ValueError('OCR ambiguous row')
    return {k:[D(x)*D(10)**(sp['scale']-6) for x in v[0]] for k,v in result.items()}

def extract(raw,sp,data):
    if sha256(raw).hexdigest()!=sp['raw_sha256']:raise ValueError('archive hash')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=sp['pdf_sha256']:raise ValueError('PDF hash')
    intro=subprocess.run(['pdftotext','-layout','-f','1','-l','14','-','-'],input=pdf,capture_output=True,check=True,timeout=18).stdout.decode()
    if sp['ticker']!='MRKV':identity_check(intro,sp)
    results={}
    if sp.get('native'):
        pages={n:page(pdf,n) for n in {v[0] for v in sp['native'].values()}}
        for k,loc in sp['native'].items():
            p=pages[loc[0]]
            if not units(p,sp['scale']):raise ValueError('native units')
            if k.startswith(('short_','long_')):
                h='Краткосрочные обязательства' if k.startswith('short_') else 'Долгосрочные обязательства'
                if p.count(h)!=1:raise ValueError('debt section')
                p=p.split(h,1)[1]
                if k.startswith('long_'):p=p.split('Краткосрочные обязательства',1)[0]
            if k=='cfo' and sp['ticker']=='GMKN':
                # The pre-tax cash subtotal shares its first wrapped line; select
                # only the explicitly named net cash-flow total.
                lines=p.splitlines()
                hits=[i for i,l in enumerate(lines[:-1]) if normalized(l)==normalized(loc[1]) and normalized(re.split(r'\s{2,}',lines[i+1].strip())[0])==normalized(loc[2])]
                if len(hits)!=1:raise ValueError('ambiguous net CFO')
                p='\n'.join(lines[hits[0]:hits[0]+2])
            results[k]=read_row(p,loc,sp['scale'])
        if any(a!=b+c for a,b,c in zip(results['group_profit'],results['owner_profit'],results['minority_profit'])):raise ValueError('profit bridge')
    else:
        if not data or sha256((data/'rus.traineddata').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('OCR model hash')
        with TemporaryDirectory() as td:
            d=Path(td);p=d/'report.pdf';p.write_bytes(pdf)
            if sp['ticker']=='MRKV':
                for dpi in (200,300):
                    _,_,cover=ordered(read_page(p,data,d,1,dpi))
                    title=string(v for row in cover for v in row)
                    if not all(x in title for x in ('россети волга','консолидированная финансовая отчетность','30 сентября 2026 года')):raise ValueError('OCR cover identity')
            for n,l in sp['ocr'].items():
                a=ocr_rows(read_page(p,data,d,int(n),280 if sp['id']=='1925093' else 200),sp,l)
                b=ocr_rows(read_page(p,data,d,int(n),300),sp,l)
                if a!=b or set(a)!=set(l['rows']):raise ValueError('OCR consensus/page '+n+' '+str(sorted(set(l['rows'])-set(a)))+' '+str(sorted(set(l['rows'])-set(b))))
                results.update(a)
    for k,v in results.items():
        if ('interest' in k or k in ('ppe','intangibles','purchases')) and any(x>0 for x in v):raise ValueError('payment sign')
        if k in ('cash','short_debt','long_debt','long_lease','short_lease','construction_liabilities') and any(x<0 for x in v):raise ValueError('balance sign')
    return results

def combine(f):
    r=dict(f);p=r['purchases'] if 'purchases' in r else [x+y for x,y in zip(r['ppe'],r['intangibles'])]
    r['cash_purchase_rows']=p
    r['cfo_less_purchases']=[a+b for a,b in zip(r['cfo'],p)]
    if 'capitalized_interest' in r:
        r['cfo_less_purchases_and_capitalized_interest']=[a+b+c for a,b,c in zip(r['cfo_less_purchases'],r['capitalized_interest'],r['capitalized_supplier_interest'])]
    if 'financing_interest' in r:
        start=r.get('cfo_less_purchases_and_capitalized_interest',r['cfo_less_purchases'])
        r['cash_after_reported_purchases_and_interest']=[a+b+c for a,b,c in zip(start,r['financing_interest'],r.get('financing_supplier_interest',[D(0),D(0)]))]
    if 'short_debt' in r:
        r['borrowings_less_cash']=[a+b-c for a,b,c in zip(r['short_debt'],r['long_debt'],r['cash'])]
        if 'short_lease' in r:r['borrowings_and_leases_less_cash']=[a+b+c for a,b,c in zip(r['borrowings_less_cash'],r['long_lease'],r['short_lease'])]
    return r

def report(state,cutoff,data,local=None,cache=None):
    if cache:cache.mkdir(parents=True,exist_ok=True)
    specs=json.loads(CATALOG.read_text())
    def one(s):
        out={k:s[k] for k in ('id','ticker','issuer','period','url','raw_sha256','pdf_sha256')}
        out.update(status='blocked',approved=False,eligible=False,valuation_packet_ready=False)
        try:
            a=state['progress'][s['key']]
            if a['issuer']!=s['issuer'] or a['ticker']!=s['ticker'] or a['source']['sha256']!=s['raw_sha256'] or a['pdf_sha256']!=s['pdf_sha256'] or a['source']['url']!=s['url'] or a['approved'] is not False or a['eligible'] is not False:raise ValueError('archive identity/revision')
            if a.get('ifrs_indicator') is not True:raise ValueError('archive IFRS indicator')
            if (a['year'],a['months'])!=tuple(map(int,s['period'][:7].split('-'))) or cutoff<date(2026,12,25) or date.fromisoformat(a['source']['retrieved_at'][:10])>cutoff:raise ValueError('date')
            if s['period']!='2025-12-31':
                if not 0<=(cutoff-date.fromisoformat(s['period'])).days<=210:raise ValueError('stale period')
                if any(r['issuer']==s['issuer'] and (r['year'],r['months'])>tuple(map(int,s['period'][:7].split('-'))) for r in state['progress'].values()):raise ValueError('newer archive period')
            raw=(local/(s['id']+'.raw')).read_bytes() if local else get_raw(s,None,cache)
            out['fields_rub_million']=combine(extract(raw,s,data));out['status']='historical_primary_rows'
        except (ValueError,TypeError,KeyError,OSError,ArithmeticError,subprocess.SubprocessError) as e:out['blocker']=str(e)[:200]
        return out
    with ThreadPoolExecutor(max_workers=2) as pool: docs=list(pool.map(one,specs))
    issuers=[]
    for ticker in ('GAZP','GMKN','MRKV'):
        good=[d for d in docs if d['ticker']==ticker and d['status']=='historical_primary_rows']
        current=next((d for d in good if d['period']!='2025-12-31'),None)
        annual=next((d for d in good if d['period']=='2025-12-31'),None)
        r=dict(ticker=ticker,status='blocked',approved=False,eligible=False,valuation_packet_ready=False)
        if current:
            r.update(issuer=current['issuer'],period=current['period'],fields_rub_million=current['fields_rub_million'],status='historical_interim_only')
            if annual and ticker=='GAZP':
                a=annual['fields_rub_million'];b=current['fields_rub_million']
                r.update(status='historical_ttm_classification_caveat',ttm_rub_million={k:a[k][0]+b[k][0]-b[k][1] for k in a if k in b})
        r['limitations']={'GAZP':['CFO excludes financing interest; separately reported capitalized and supplier financing interest included only in expanded cash bridge; 9M 2025 comparative reclassified: RUB 10,212m operating to financing interest and 46,652m financing to capitalized supplier interest (note 4/page 10); raw TTM individual lines are mixed classification; combined bridge removes these classification effects only; balance borrowings less cash is not company-defined net debt, leases and construction obligations are separately shown'],
        'GMKN':['financing interest separate from CFO; no annual bridge; rubles from original statements, not US dollar release; no cash-flow forecast'],
        'MRKV':['CFO already contains cash interest and lease interest; nine-month data only, no forecast']}[ticker]
        issuers.append(r)
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),currency='RUB',unit='million',documents=docs,issuers=issuers,verified_valuations=0,limitations=['historical cash proxies exclude other investing/financing movements and lease principal; not FCFF or distributable cash','no trade, independent perimeter or fair-value approval'])
def main():
    p=argparse.ArgumentParser()
    for k in ('state','output','data'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cache',type=Path)
    a=p.parse_args();r=report(json.loads(a.state.read_text()),a.as_of,a.data,a.local_archive_dir,a.cache)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,default=str)+'\n')
    print('LARGE ISSUER CASH DEBT',[(d['ticker'],d['period'],d['status'],d.get('blocker')) for d in r['documents']])
if __name__=='__main__':main()
