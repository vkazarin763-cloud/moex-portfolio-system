"""Exact-revision historical rows; preserve presentation currency and limited scope.
No forecast, approval, valuation, or trade.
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
from ..cashflows.statements import unpack_pdf, normalized

CATALOG=Path(__file__).with_name('remaining_corporate_catalog.json')

def extract(raw,s):
    if sha256(raw).hexdigest()!=s['raw_sha256']:raise ValueError('source revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=s['pdf_sha256']:raise ValueError('PDF revision')
    intro=normalized(' '.join(page(pdf,n) for n in s['identity_pages']))
    if not all(normalized(x) in intro for x in s['identity']):raise ValueError('identity or disclosure scope')
    pages={n:page(pdf,n) for n in {v[0] for v in s['fields'].values()}}
    for n,p in pages.items():
        valid=units(p,s['scale']) if s['currency']=='RUB' else 'млн долл. сша' in normalized(p)[:800]
        if not valid:raise ValueError('wrong presentation currency/scale '+str(n))
    out={}
    for k,loc in s['fields'].items():
        p=pages[loc[0]]
        if k in s.get('sections',{}):
            start,end=s['sections'][k]
            if p.count(start)!=1:raise ValueError('section missing/ambiguous '+k)
            p=p.split(start,1)[1]
            if end:
                if p.count(end)!=1:raise ValueError('end section missing/ambiguous '+k)
                p=p.split(end,1)[0]
        out[k]=read_row(p,loc,s['scale'])
        if k in ('purchases','ppe','intangibles','financing_interest','capitalized_interest','lease_principal') and any(v>0 for v in out[k]):raise ValueError('payment sign '+k)
    if 'cfo' in out:
        p=out.get('purchases') or [a+b for a,b in zip(out['ppe'],out['intangibles'])]
        out['cfo_less_reported_purchases']=[a+b for a,b in zip(out['cfo'],p)]
        adjustments=[out[k] for k in ('capitalized_interest','financing_interest','lease_principal') if k in out]
        if adjustments:out['cfo_less_purchases_and_separate_payments']=[sum(v) for v in zip(out['cfo_less_reported_purchases'],*adjustments)]
    if 'short_debt' in out:
        out['borrowings_less_cash']=[a+b-c for a,b,c in zip(out['short_debt'],out['long_debt'],out['cash'])]
    if s['ticker']=='RNFT':
        audit=normalized(page(pdf,3))
        if not all(x in audit for x in ('может быть истребована кредиторами досрочно','114 428 млн руб. и 42 509 млн руб.','занижены показатели строки')):raise ValueError('qualification revision')
        callable_debt=[D(114428),D(42509)]
        if any(a>b for a,b in zip(callable_debt,out['long_debt'])):raise ValueError('qualification exceeds debt')
        out['potentially_callable_debt']=callable_debt
        out['short_debt_if_reclassified']=[a+b for a,b in zip(out['short_debt'],callable_debt)]
        out['long_debt_if_reclassified']=[a-b for a,b in zip(out['long_debt'],callable_debt)]
    return out

def report(state,cutoff,local=None,cache=None):
    if cache:cache.mkdir(parents=True,exist_ok=True)
    specs=json.loads(CATALOG.read_text())
    def one(s):
        r={k:s[k] for k in ('ticker','issuer','period','url','raw_sha256','pdf_sha256','currency','basis','limitations')}
        r.update(status='blocked',approved=False,eligible=False,valuation_packet_ready=False)
        try:
            a=state['progress'][s['key']]
            if a['issuer']!=s['issuer'] or a['ticker']!=s['ticker'] or a['source']['url']!=s['url'] or a['source']['sha256']!=s['raw_sha256'] or a['pdf_sha256']!=s['pdf_sha256'] or a['approved'] is not False or a['eligible'] is not False:raise ValueError('archive identity/revision')
            period=date.fromisoformat(s['period'])
            if (a['year'],a['months'])!=(period.year,period.month) or not 0<=(cutoff-period).days<=210 or date.fromisoformat(a['source']['retrieved_at'][:10])>cutoff:raise ValueError('period or cutoff')
            if any(x['issuer']==s['issuer'] and (x['year'],x['months'])>(period.year,period.month) for x in state['progress'].values()):raise ValueError('newer archive report')
            r['fields_million']=extract(get_raw(s,local,cache),s)
            r['status']='historical_'+s['basis']
        except (ValueError,TypeError,KeyError,OSError,ArithmeticError,RuntimeError,subprocess.SubprocessError) as e:r['blocker']=str(e)[:160]
        return r
    with ThreadPoolExecutor(max_workers=3) as pool:rows=list(pool.map(one,specs))
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),rows=rows,verified_valuations=0,limitations=['historical fields in each issuer presentation currency, not translated or normalized FCF','separate debt reclassification for qualified review, not confirmed actual acceleration','no trade or valuation'])

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--state',type=Path,required=True);p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cache',type=Path)
    a=p.parse_args()
    r=report(json.loads(a.state.read_text()),a.as_of,a.local_archive_dir,a.cache)
    a.output.write_text(json.dumps(r,default=str,ensure_ascii=False,indent=2)+'\n')
    print('REMAINING CORPORATE',[(x['ticker'],x['status'],x.get('blocker')) for x in r['rows']])
if __name__=='__main__':main()
