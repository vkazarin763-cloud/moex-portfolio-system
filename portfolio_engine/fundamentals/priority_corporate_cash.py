"""Reconcile priority corporate cash rows with explicit disclosure scope.
A redacted current value is never substituted with prior-period data or zero.
"""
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
from .fresh_primary_sources import page, units, identity_check, get_raw, partial_identity
from .held_cash_bridge import read_row
from ..cashflows.ocr_cashflow_review import MODEL_SHA
from ..cashflows.statements import normalized, unpack_pdf
CATALOG=Path(__file__).with_name('priority_corporate_catalog.json')

def redactions(text,labels,period):
    t=normalized(text)
    if 'в тысячах российских рублей' not in t or not all(v in t for v in ('30 июня','2026 года','2025 года')):raise ValueError('redaction page date/unit')
    for label in labels:
        # Redaction glyph must be first cell; second cell is explicitly a prior period.
        if len(re.findall(r'(?m)^\s*'+re.escape(label)+r'\s+[хx]\.?\s+\d',text.lower()))!=1:raise ValueError('redaction marker missing '+label)
    return list(labels)

def redacted(pdf,s,data):
    if data is None or sha256((data/'rus.traineddata').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('OCR model hash')
    partial_identity(pdf,s,data)
    result=[]
    with TemporaryDirectory() as d:
        path=Path(d)/'report.pdf';path.write_bytes(pdf)
        for n,labels in ((2,('итого активы','итого капитал')),(3,('выручка по договорам с покупателями','операционная прибыль','прибыль за период'))):
            for dpi in (180,240):
                prefix=Path(d)/f'p{n}-{dpi}'
                subprocess.run(['pdftoppm','-f',str(n),'-l',str(n),'-r',str(dpi),'-singlefile','-gray',str(path),str(prefix)],capture_output=True,check=True,timeout=20)
                out=subprocess.run(['tesseract',str(prefix)+'.pgm','stdout','--tessdata-dir',str(data),'-l','rus','--psm','6'],capture_output=True,check=True,timeout=25).stdout.decode()
                redactions(out,labels,s['period'])
            result.extend(labels)
    return result

def extract(raw,s,data):
    if sha256(raw).hexdigest()!=s['raw_sha256']:raise ValueError('archive hash')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=s['pdf_sha256']:raise ValueError('PDF hash')
    if s['basis']=='partial_redacted':return {},redacted(pdf,s,data)
    intro=subprocess.run(['pdftotext','-layout','-f','1','-l','14','-','-'],input=pdf,capture_output=True,check=True,timeout=18).stdout.decode()
    identity_check(intro,s)
    t=normalized(intro)
    if s['basis']=='limited_disclosure':
        if not re.search(r'не является (?:промежуточной сокращенной )?финансовой отчетностью,? подготовленной в соответствии',t):raise ValueError('limited disclosure basis not found')
    if s['basis']=='qualified_disclosure' and s['period']=='2025-12-31' and not all(x in t for x in ('мнение с оговоркой','конечной','контролирующей стороны')):raise ValueError('annual audit qualification missing')
    if s['basis']=='qualified_disclosure' and s['period']=='2026-06-30':
        if not all(x in t for x in ('вывод с оговоркой','конечной контролирующей стороны','связанных сторон')):raise ValueError('review qualification missing')
        toc=normalized(page(pdf,2))
        if 'отчет о движении денежных средств' in toc:raise ValueError('cashflow now in disclosure')
    pages={n:page(pdf,n) for n in {v[0] for v in s['fields'].values()}}
    result={}
    for k,l in s['fields'].items():
        n=l[0];p=pages[n]
        if not units(p,s['scale']):
            if n not in s.get('continuation',[]) or 'продолжение. начало на предыдущей странице' not in normalized(p) or not units(pages[n-1],s['scale']):raise ValueError('units page '+str(n))
        if s['ticker']=='PLZL' and s['period']=='2026-06-30':
            if k in ('owner_profit','minority_profit'):p=p.split('Итого совокупные доходы за период',1)[0]
            if k in ('short_debt','long_debt'):
                h='Краткосрочные обязательства' if k=='short_debt' else 'Долгосрочные обязательства'
                if p.count(h)!=1:raise ValueError('debt section')
                p=p.split(h,1)[1]
                if k=='long_debt':p=p.split('Краткосрочные обязательства',1)[0]
        if s['ticker']=='FIXR' and k=='cfo':
            if p.count('Чистые денежные потоки от операций')!=1:raise ValueError('net CFO section')
            p=p.split('Чистые денежные потоки от операций',1)[1]
        result[k]=read_row(p,l,s['scale'])
        if k in ('ppe','intangibles','purchases','cash_interest_paid','lease_interest','lease_payments_financing','dividends_paid','supplier_factor_out','recourse_factor_out','financing_interest') and any(v>0 for v in result[k]):raise ValueError('payment sign')
    if 'owner_profit' in result and any(a!=b+c for a,b,c in zip(result['profit'],result['owner_profit'],result['minority_profit'])):raise ValueError('profit bridge')
    if 'assets' in result and any(a!=b+c+d for a,b,c,d in zip(result['assets'],result['liabilities'],result['owner_equity'],result['minority_equity'])):raise ValueError('balance bridge')
    return combine(result),[]

def combine(f):
    r=dict(f)
    if 'cfo' not in r:return r
    p=r['purchases'] if 'purchases' in r else [x+y for x,y in zip(r['ppe'],r.get('intangibles',[D(0),D(0)]))]
    r['reported_purchase_rows']=p
    r['cfo_less_reported_purchases']=[a+b for a,b in zip(r['cfo'],p)]
    if 'lease_payments_financing' in r:r['cfo_less_purchases_and_financing_lease_payments']=[a+b for a,b in zip(r['cfo_less_reported_purchases'],r['lease_payments_financing'])]
    if 'financing_interest' in r:r['cfo_less_purchases_lease_and_financing_interest']=[a+b for a,b in zip(r['cfo_less_purchases_and_financing_lease_payments'],r['financing_interest'])]
    if 'supplier_factor_in' in r:r['net_financing_factoring']=[sum(v) for v in zip(*(r[k] for k in ('supplier_factor_in','supplier_factor_out','recourse_factor_in','recourse_factor_out')))]
    return r
def report(state,cutoff,data,local=None,cache=None):
    if cache:cache.mkdir(parents=True,exist_ok=True)
    specs=json.loads(CATALOG.read_text())
    def one(s):
        out={k:s[k] for k in ('id','ticker','issuer','period','url','raw_sha256','pdf_sha256','basis')}
        out.update(status='blocked',approved=False,eligible=False,valuation_packet_ready=False)
        try:
            if cutoff<date(2026,12,25):raise ValueError('future review')
            if 'key' in s:
                a=state['progress'][s['key']]
                if a['issuer']!=s['issuer'] or a['ticker']!=s['ticker'] or a['source']['sha256']!=s['raw_sha256'] or a['pdf_sha256']!=s['pdf_sha256'] or a['source']['url']!=s['url'] or a['approved'] is not False or a['eligible'] is not False:raise ValueError('archive identity/revision')
                if (a['year'],a['months'])!=tuple(map(int,s['period'][:7].split('-'))) or date.fromisoformat(a['source']['retrieved_at'][:10])>cutoff:raise ValueError('archive date')
            elif date.fromisoformat(s['reviewed'])>cutoff:raise ValueError('future source')
            if s['period']!='2025-12-31':
                if not 0<=(cutoff-date.fromisoformat(s['period'])).days<=210:raise ValueError('stale period')
                if any(r['issuer']==s['issuer'] and (r['year'],r['months'])>tuple(map(int,s['period'][:7].split('-'))) for r in state['progress'].values()):raise ValueError('newer archive period')
            raw=(local/(s['id']+'.raw')).read_bytes() if local else get_raw(s,None,cache)
            fields,redacted_labels=extract(raw,s,data);out['fields_rub_million']=fields
            out['status']={'partial_redacted':'partial_redacted_confirmed','qualified_disclosure':'historical_qualified','limited_disclosure':'historical_disclosure_limited','native_ifrs_historical':'historical_primary_rows'}[s['basis']]
            if redacted_labels:out['current_redacted_labels']=redacted_labels
        except (ValueError,TypeError,KeyError,OSError,ArithmeticError,subprocess.SubprocessError) as e:out['blocker']=str(e)[:200]
        return out
    with ThreadPoolExecutor(max_workers=2) as pool: docs=list(pool.map(one,specs))
    issuers=[]
    for ticker in ('UPRO','PLZL','NMTP','FIXR','OZPH'):
        good=[d for d in docs if d['ticker']==ticker and d['status']!='blocked']
        current=next((d for d in good if d['period']!='2025-12-31'),None);annual=next((d for d in good if d['period']=='2025-12-31'),None)
        r=dict(ticker=ticker,status='blocked',approved=False,eligible=False,valuation_packet_ready=False)
        if current:
            b=current['fields_rub_million'];r.update(issuer=current['issuer'],period=current['period'],fields_rub_million=b,status=current['status'],basis=current['basis'])
            if current.get('current_redacted_labels'):r['current_redacted_labels']=current['current_redacted_labels']
            if annual and 'cfo' in b:
                a=annual['fields_rub_million'];r['ttm_rub_million']={k:a[k][0]+b[k][0]-b[k][1] for k in a if k in b}
            elif annual:r['annual_context_rub_million']=annual['fields_rub_million']
        r['limitations']={'UPRO':['current balance and earnings cells printed as redaction glyph X; prior-year figures are not current; no current cashflow statement'],
         'PLZL':['current disclosed report omits cashflow and has qualified review on related parties / ultimate controlling party; no TTM cash bridge, no current net debt as cash not separately disclosed'],
         'NMTP':['both disclosed reports explicitly state they are not IFRS financial statements; sensitive items excluded/aggregated, historical cash bridge on limited basis; purchase row is PPE only'],
         'FIXR':['2025 issuer is PJSC Fix Price, not foreign Fix Price Group PLC; financing lease payments are separate from CFO; no normalized forecast'],
         'OZPH':['lease principal and recourse/supplier factoring financing flows separate; changes in working capital and factoring require normalization']}[ticker]
        issuers.append(r)
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),currency='RUB',unit='million',documents=docs,issuers=issuers,verified_valuations=0,limitations=['historical cash proxies excluding other cash movements, not comprehensive FCF','never fill redacted values from prior periods','no approval or trade'])
def main():
    p=argparse.ArgumentParser()
    for k in ('state','output','data'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cache',type=Path)
    a=p.parse_args();r=report(json.loads(a.state.read_text()),a.as_of,a.data,a.local_archive_dir,a.cache)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,default=str)+'\n')
    print('PRIORITY CORPORATE CASH',[(d['ticker'],d['period'],d['status'],d.get('blocker')) for d in r['documents']])
if __name__=='__main__':main()
