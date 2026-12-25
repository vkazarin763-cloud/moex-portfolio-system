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
import re
from tempfile import TemporaryDirectory
from ..cashflows.ocr_cashflow_review import MODEL_SHA
from concurrent.futures import ThreadPoolExecutor
from .fresh_primary_sources import page, units, get_raw
from .held_cash_bridge import read_row
from ..cashflows.statements import unpack_pdf, normalized

CATALOG=Path(__file__).with_name('remaining_corporate_catalog.json')

def scanned_fields(pdf,s,data):
    if data is None or sha256((data/'rus.traineddata').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('OCR model hash')
    scan=s['scan'];outputs=[]
    with TemporaryDirectory() as td:
        d=Path(td);p=d/'report.pdf';p.write_bytes(pdf)
        for dpi in scan['dpi']:
            out=d/str(dpi)
            subprocess.run(['pdftoppm','-f',str(scan['page']),'-l',str(scan['page']),'-r',str(dpi),'-singlefile','-gray',str(p),str(out)],capture_output=True,check=True,timeout=25)
            text=subprocess.run(['tesseract',str(out)+'.pgm','stdout','--tessdata-dir',str(data),'-l','rus','--psm','6'],capture_output=True,check=True,timeout=30).stdout.decode()
            outputs.append(verify_scanned_text(text,s))
    if outputs[0]!=outputs[1]:raise ValueError('OCR render disagreement')
    return outputs[0]

def verify_scanned_text(text,s):
    t=normalized(text)
    if not units(t,s['scale']) or not all(normalized(x) in t for x in s['identity']):raise ValueError('scan identity or currency')
    scan=s['scan'];f={}
    for k,item in scan['tokens'].items():
        label,first,last=item[:3]
        # Exact source revision has been visually reviewed; allow only observed
        # grouping differences, never silently coerce arbitrary OCR cells.
        pattern=r'^'+re.escape(normalized(label)).replace(r'\ /',r'\s*/')+r'\s+(.+)$'
        matches=[m.group(1).replace(' ','') for line in text.splitlines() if (m:=re.fullmatch(pattern,normalized(line)))]
        if len(matches)!=1:raise ValueError('scan row missing/ambiguous '+k)
        tail=matches[0]
        if tail not in [first+last,*item[3:]]:raise ValueError('scan row values '+k)
        vals=[]
        for x in (first,last):
            if x in ('-','—','_'):vals.append(D(0))
            else:vals.append(D(x.replace('(','-').replace(')','')))
        f[k]=[v*D(10)**(s['scale']-6) for v in vals]
    # PRFN prior CFO OCR repeatedly read 190296 instead of 790296. Exact
    # primary page visually reviewed, arithmetic validates both periods.
    expected=[sum(v) for v in zip(f['pretax_operating_cash'],f['operating_interest'],f['income_tax_paid'],f.get('operating_interest_received',[D(0),D(0)]))]
    tolerance=D(str(scan.get('rounding_tolerance_million',0)))
    if any(abs(a-b)>tolerance for a,b in zip(f['cfo'],expected)):raise ValueError('scan CFO reconciliation')
    return {k:v for k,v in f.items() if k in s['fields']}

def extract(raw,s,data=None):
    if sha256(raw).hexdigest()!=s['raw_sha256']:raise ValueError('source revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=s['pdf_sha256']:raise ValueError('PDF revision')
    if s.get('scan'):
        out=scanned_fields(pdf,s,data)
        return combine(out,s,pdf)
    intro=normalized(' '.join(page(pdf,n) for n in s['identity_pages']))
    if not all(normalized(x) in intro for x in s['identity']):raise ValueError('identity or disclosure scope')
    pages={n:page(pdf,n) for n in {v[0] for v in s['fields'].values()}}
    for n,p in pages.items():
        valid=units(p,s['scale']) if s['currency']=='RUB' else 'млн долл. сша' in normalized(p)[:800]
        if not valid:
            if n not in s.get('continuation',[]) or 'продолжение' not in normalized(p)[:400] or not units(page(pdf,n-1),s['scale']):raise ValueError('wrong presentation currency/scale '+str(n))
    out={}
    for k,loc in s['fields'].items():
        p=pages[loc[0]].replace('─','–')
        if k in s.get('sections',{}):
            start,end=s['sections'][k]
            if p.count(start)!=1:raise ValueError('section missing/ambiguous '+k)
            p=p.split(start,1)[1]
            if end:
                if p.count(end)!=1:raise ValueError('end section missing/ambiguous '+k)
                p=p.split(end,1)[0]
        out[k]=read_row(p,loc,s['scale'])
        if k in ('purchases','ppe','intangibles','financing_interest','capitalized_interest','lease_principal','creation_intangibles','acquisitions') and any(v>0 for v in out[k]):raise ValueError('payment sign '+k)
    return combine(out,s,pdf)

def combine(out,s,pdf):
    if 'cfo' in out:
        p=out.get('purchases') or [a+b+c for a,b,c in zip(out['ppe'],out['intangibles'],out.get('creation_intangibles',[D(0),D(0)]))]
        out['cfo_less_reported_purchases']=[a+b for a,b in zip(out['cfo'],p)]
        adjustments=[out[k] for k in ('capitalized_interest','financing_interest','lease_principal') if k in out]
        if adjustments:out['cfo_less_purchases_and_separate_payments']=[sum(v) for v in zip(out['cfo_less_reported_purchases'],*adjustments)]
        if 'acquisitions' in out:out['cfo_less_purchases_and_acquisitions']=[a+b for a,b in zip(out['cfo_less_reported_purchases'],out['acquisitions'])]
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

def report(state,cutoff,local=None,cache=None,data=None):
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
            r['fields_million']=extract(get_raw(s,local,cache),s,data)
            r['status']='historical_'+s['basis']
        except (ValueError,TypeError,KeyError,OSError,ArithmeticError,RuntimeError,subprocess.SubprocessError) as e:r['blocker']=str(e)[:160]
        return r
    with ThreadPoolExecutor(max_workers=3) as pool:rows=list(pool.map(one,specs))
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),rows=rows,verified_valuations=0,limitations=['historical fields in each issuer presentation currency, not translated or normalized FCF','separate debt reclassification for qualified review, not confirmed actual acceleration','no trade or valuation'])

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--state',type=Path,required=True);p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cache',type=Path);p.add_argument('--data',type=Path)
    a=p.parse_args()
    r=report(json.loads(a.state.read_text()),a.as_of,a.local_archive_dir,a.cache,a.data)
    a.output.write_text(json.dumps(r,default=str,ensure_ascii=False,indent=2)+'\n')
    print('REMAINING CORPORATE',[(x['ticker'],x['status'],x.get('blocker')) for x in r['rows']])
if __name__=='__main__':main()
