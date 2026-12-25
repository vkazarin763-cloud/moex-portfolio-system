"""Audit current disclosure basis and auditor qualifications; research only.

Positive basis assertions and absent warning text do NOT certify IFRS compliance,
audit quality, completeness, fair value or eligibility. Exact source revision required.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from .held_evidence_ledger import assert_research, hash_file, source_ref, CATALOGS
from .held_primary_source_pilot import UWGN, UWGN_HASH
from ..cashflows.ocr_cashflow_review import MODEL_SHA
from ..cashflows.statements import normalized, unpack_pdf
from ..cashflows.raw_source_cache import acquire

HERE=Path(__file__).parent
VERSION='basis-audit-v1'
LIMIT=30_000_000
# Distinguish ordinary IAS 34 condensed reporting from explicitly restricted disclosures.
PATS={
 'explicit_not_ifrs':r'не является(?: и не заменяет)? (?:промежуточн\w+ |сокращенн\w+ |консолидированн\w+ )*финансов\w+ отчетност\w+(?:,| группы,)?\s+подготовленн\w+ в соответствии с.{0,110}?(?:мсфо|международн\w+ стандарт\w+ финансовой отчетности)',
 'incomplete_ifrs_kit':r'не является полным комплектом (?:промежуточн\w+ |сокращенн\w+ |консолидированн\w+ )*финансов\w+ отчетност\w+.{0,140}?(?:мсфо|международн\w+ стандарт\w+ финансовой отчетности)',
 'restricted_disclosure':r'(?:путем исключения и агрегирования сведений|с исключением \(в том числе методом агрегации\) сведений|с исключением информации о сегментах деятельности|подготовленная с изъятием определенных сведений|раскрываемая (?:промежуточн\w+ |сокращенн\w+ |консолидированн\w+ )*финансовая отчетность не содержит всей необходимой информации)',
 'government_limited':r'решени\w+ о раскрытии финансовой информации в представленном объеме',
 'summary_statement':r'обобщенн\w+ (?:промежуточн\w+ |публикуем\w+ |сокращенн\w+ |консолидированн\w+ ){0,5}финансов\w+ отчетност\w+',
 'results_excerpt':r'неаудированные финансовые результаты в соответствии с международными стандартами финансовой отчетности',
 'ifrs_basis_assertion':r'(?:подготовлен[ао]|составлен[ао]) в соответствии с(?:о)? (?:требованиями )?(?:(?:стандартами|стандартом|стандарта) )?(?:мсфо|международным стандартом финансовой отчетности|международными стандартами финансовой отчетности)',
 'qualified_opinion':r'(?:мнение с оговоркой|вывод с оговоркой|основание для (?:вывода|выражения мнения) с оговоркой)',
 'adverse_opinion':r'(?:отрицательное мнение|основание для выражения отрицательного мнения)',
 'disclaimer':r'(?:отказ от выражения мнения|основание для отказа от выражения мнения)',
 'review_text':r'(?:мы провели обзорную проверку|на основе проведенной нами обзорной проверки|мы провели аудит прилагаемой|по нашему мнению, прилагаемая)',
 'explicit_unmodified':r'немодифицированн\w+ (?:мнение|заключение|вывод)'
}
NEG={'explicit_not_ifrs','incomplete_ifrs_kit','restricted_disclosure','government_limited','summary_statement','results_excerpt'}
QUAL={'qualified_opinion','adverse_opinion','disclaimer'}
def flags(text,n,method):
    t=normalized(text)
    found={}
    for k,p in PATS.items():
        # Opinion phrases elsewhere (e.g. accounting notes, historical audit) are
        # not treated as a current auditor statement.
        if k in QUAL|{'review_text','explicit_unmodified'} and n>7:continue
        if k=='results_excerpt' and n>2:continue
        if k=='summary_statement' and n>4:continue
        m=re.search(p,t)
        if m:found[k]=dict(page=n,method=method,phrase=m.group()[:170])
    return found
def classify(hits,unconfirmed=None,redacted=False):
    keys=set(hits)
    if redacted:basis='redacted_current_disclosure'
    elif 'explicit_not_ifrs' in keys:basis='explicit_not_ifrs'
    elif keys & {'incomplete_ifrs_kit','restricted_disclosure','government_limited'}:basis='restricted_or_incomplete_disclosure'
    elif 'summary_statement' in keys:basis='summary_disclosure'
    elif 'results_excerpt' in keys:basis='results_excerpt'
    elif 'ifrs_basis_assertion' in keys:basis='ifrs_basis_assertion_observed'
    else:basis='basis_not_established'
    if 'adverse_opinion' in keys:review='adverse_opinion_text'
    elif 'disclaimer' in keys:review='disclaimer_text'
    elif 'qualified_opinion' in keys:review='qualified_opinion_or_review_text'
    elif 'explicit_unmodified' in keys:review='explicit_unmodified_text'
    elif 'review_text' in keys:review='review_text_no_qualification_detected'
    else:review='review_not_established'
    return dict(basis=basis,review=review,signals=hits,unconfirmed_ocr_signals=unconfirmed or {},
                assurance_complete=False,approved=False,eligible=False,valuation_packet_ready=False)

def audit_pdf(pdf,data,redacted=False):
    out=subprocess.run(['pdftotext','-layout','-f','1','-l','20','-','-'],input=pdf,capture_output=True,check=True,timeout=22).stdout.decode()
    if len(out)>2_000_000:raise ValueError('text limit')
    pages=out.split('\f')
    if pages and not pages[-1].strip():pages.pop()
    hits={}
    for n,p in enumerate(pages,1):
        for k,v in flags(p,n,'native_text').items():hits.setdefault(k,v)
    blanks=[i for i,p in enumerate(pages,1) if len(p.strip())<70]
    initial=classify(hits,redacted=redacted);chosen=[];unconfirmed={}
    if data and blanks:
        # Scan bounded front matter for qualifications, and note heading for
        # basis where an issuer publishes image-only pages.
        basis_unknown=initial['basis']=='basis_not_established'
        review_unknown=initial['review']=='review_not_established'
        if redacted:chosen=[1] if 1 in blanks else []
        elif basis_unknown:
            chosen=[i for i in (1,3,4,5,8,9,10,11,12) if i in blanks][:9]
        elif review_unknown:
            chosen=[i for i in (3,4,5,2,6) if i in blanks][:2]
        if chosen:
            if sha256((data/'rus.traineddata').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('OCR model hash')
            with TemporaryDirectory() as td:
                p=Path(td)/'report.pdf';p.write_bytes(pdf)
                def one(n,dpi):
                    prefix=Path(td)/f'p{n}-{dpi}'
                    subprocess.run(['pdftoppm','-f',str(n),'-l',str(n),'-r',str(dpi),'-singlefile','-gray',str(p),str(prefix)],capture_output=True,check=True,timeout=20)
                    t=subprocess.run(['tesseract',str(prefix)+'.pgm','stdout','--tessdata-dir',str(data),'-l','rus','--psm','6'],capture_output=True,check=True,timeout=25).stdout.decode()
                    return flags(t,n,f'ocr_{dpi}')
                for n in chosen:
                    a=one(n,180)
                    if not a:continue
                    b=one(n,240)
                    for k,v in a.items():
                        if k in b:hits.setdefault(k,dict(v,method='ocr_180_and_240'))
                        else:unconfirmed.setdefault(k,v)
                    for k,v in b.items():
                        if k not in a:unconfirmed.setdefault(k,v)
    r=classify(hits,unconfirmed,redacted)
    r.update(native_pages=len(pages),empty_native_pages=blanks,ocr_pages=chosen)
    return r

def exact_sources(state,coverage,ledger):
    base={r['issuer']:r for r in coverage['rows']}
    pinned=[]
    for f in set(CATALOGS.values()):pinned.extend(json.loads((HERE/f).read_text()))
    sources=[]
    for r in ledger['rows']:
        issuer=r['issuer'];ticker=r['tickers'][0]
        if issuer not in base or r['tickers']!=base[issuer]['tickers']:raise ValueError('coverage identity mismatch')
        source=dict(issuer=issuer,ticker=ticker,tickers=r['tickers'],period=r['effective_period'],gross_mark_rub=r['gross_mark_rub'],primary_numeric=r['primary_numeric'],redacted=any(e.get('redacted_labels') for e in r['evidence']))
        try:
            if len(r['tickers'])!=1 or not r['effective_period_current']:raise ValueError('no unique current report')
            refs={}
            for e in r['evidence']:
                for v in e['source_refs']:
                    if v['period']==r['effective_period']:refs[(v['url'],v['pdf_sha256'])]=v
            if not refs:
                keys=base[issuer]['candidate_keys']
                if len(keys)!=1:raise ValueError('archive candidate missing/ambiguous')
                v=source_ref(state,keys[0],issuer,ticker)
            elif len(refs)==1:v=next(iter(refs.values()))
            else:raise ValueError('conflicting current PDF revisions')
            if v['period']!=r['effective_period']:raise ValueError('period mismatch')
            # Bind every source either to the current archive, an exact reviewed
            # catalogue, or the previously approved research-only UWGN original.
            if v.get('key'):
                match=source_ref(state,v['key'],issuer,ticker)
                if any(v.get(k)!=match[k] for k in ('url','raw_sha256','pdf_sha256','period')):raise ValueError('archive source mismatch')
            else:
                candidates=[s for s in pinned if s.get('ticker')==ticker and s['issuer']==issuer and s['period']==v['period'] and s['url']==v['url'] and s['pdf_sha256']==v['pdf_sha256'] and s.get('raw_sha256')==v.get('raw_sha256')]
                if not candidates and not (ticker=='UWGN' and v['url']==UWGN and v['pdf_sha256']==UWGN_HASH and not v.get('raw_sha256')):raise ValueError('unreviewed external source')
            if not re.fullmatch(r'[a-f0-9]{64}',v['pdf_sha256']):raise ValueError('PDF hash format')
            source.update(ref=v,status='ready')
        except (ValueError,TypeError,KeyError) as e:source.update(status='blocked',blocker=str(e))
        sources.append(source)
    return sources

def fetch(s,local,cache):
    ref=s['ref'];key=ref.get('raw_sha256') or ref['pdf_sha256']
    p=cache/(key+'.raw') if cache else None
    if local:raw=(local/(s['ticker']+'.raw')).read_bytes()
    else:
        def download():
            with urlopen(ref['url'],timeout=25) as r:
                if r.geturl()!=ref['url']:raise ValueError('redirect changed source')
                return r.read(LIMIT+1)
        if ref.get('raw_sha256'):
            raw=acquire(ref['raw_sha256'],LIMIT,p,download,role=cache.name if cache else 'reporting-basis')
        elif p and p.exists():raw=p.read_bytes()
        else:raw=download()
    if not 0<len(raw)<=LIMIT or (ref.get('raw_sha256') and sha256(raw).hexdigest()!=ref['raw_sha256']):raise ValueError('raw source revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=ref['pdf_sha256']:raise ValueError('PDF revision')
    if p and not ref.get('raw_sha256') and not p.exists():p.write_bytes(raw)
    return pdf
def apply_scope(s,a):
    # Separate basis and auditor status; no conversion of historical data to fair value.
    if a['review'] in ('qualified_opinion_or_review_text','adverse_opinion_text','disclaimer_text'):return 'verify_auditor_qualification_and_perimeter'
    if a['basis']=='redacted_current_disclosure':return 'recover_complete_primary_disclosure'
    if a['basis'] in ('explicit_not_ifrs','restricted_or_incomplete_disclosure','summary_disclosure','results_excerpt'):return 'resolve_reporting_scope_and_forward_drivers'
    if a['basis']=='basis_not_established' or a['unconfirmed_ocr_signals']:return 'verify_reporting_basis_or_ocr_signal'
    if a['review']=='review_not_established':return 'verify_review_availability'
    return None

def report(state,coverage,ledger,cutoff,data,local=None,cache=None,workers=4):
    assert_research(coverage);assert_research(ledger)
    if ledger['as_of']!=cutoff.isoformat() or coverage['as_of']!=cutoff.isoformat():raise ValueError('snapshot date mismatch')
    if cache:cache.mkdir(parents=True,exist_ok=True)
    sources=exact_sources(state,coverage,ledger)
    codehash=sha256(Path(__file__).read_bytes()).hexdigest()
    def one(s):
        out=dict(s,approved=False,eligible=False,valuation_packet_ready=False)
        if s['status']=='blocked':return out
        try:
            if not 0<=(cutoff-date.fromisoformat(s['period'])).days<=210:raise ValueError('stale or future period')
            ref=s['ref'];cache_key=sha256(json.dumps([VERSION,codehash,MODEL_SHA,ref,s['redacted'],bool(data)],sort_keys=True).encode()).hexdigest()
            p=cache/(cache_key+'.json') if cache else None
            if p and p.exists():
                a=json.loads(p.read_text())
                if a.get('cache_key')!=cache_key or a.get('pdf_sha256')!=ref['pdf_sha256']:raise ValueError('cache revision')
                a=a['assessment'];out['cached']=True
            else:
                a=audit_pdf(fetch(s,local,cache),data,s['redacted']);out['cached']=False
                if p:p.write_text(json.dumps(dict(cache_key=cache_key,pdf_sha256=ref['pdf_sha256'],assessment=a),ensure_ascii=False))
            if a.get('approved') is not False or a.get('eligible') is not False or a.get('valuation_packet_ready') is not False or a.get('assurance_complete') is not False:raise ValueError('invalid cached approval')
            out.update(status='assessed',assessment=a,next_action=apply_scope(s,a))
        except (ValueError,TypeError,KeyError,OSError,ArithmeticError,subprocess.SubprocessError,RuntimeError) as e:out.update(status='blocked',blocker=str(e)[:160])
        return out
    with ThreadPoolExecutor(max_workers=workers) as pool:rows=list(pool.map(one,sources))
    assessments=[r for r in rows if r['status']=='assessed']
    numeric=[r for r in assessments if r['primary_numeric']]
    # Categories reflect evidence found, not official opinions inferred by absence.
    summary=dict(issuers=len(rows),assessed=len(assessments),blocked=len(rows)-len(assessments),
                 numeric_assessed=len(numeric),basis_counts=dict(Counter(r['assessment']['basis'] for r in assessments)),
                 review_counts=dict(Counter(r['assessment']['review'] for r in assessments)),
                 numeric_requiring_scope_or_qualification_review=sum(bool(r['next_action']) for r in numeric),
                 verified_valuations=0,assurance_complete=0)
    summary['numeric_explicit_limited_or_summary_or_qualified']=sum(
        r['assessment']['basis'] in ('explicit_not_ifrs','restricted_or_incomplete_disclosure','summary_disclosure','results_excerpt','redacted_current_disclosure')
        or r['assessment']['review'] in ('qualified_opinion_or_review_text','adverse_opinion_text','disclaimer_text') for r in numeric)
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),paper_observed_at=ledger['paper_observed_at'],summary=summary,rows=rows,
                limitations=['current reports only; annual TTM source basis requires separate review','positive assertion or absent qualification not certification','OCR is bounded; unread pages/uncertain signals remain review items','no valuation or trade change'])

def overlay(ledger,r):
    assert_research(ledger);assert_research(r)
    if ledger['as_of']!=r['as_of'] or ledger['paper_observed_at']!=r['paper_observed_at']:raise ValueError('scope/ledger date mismatch')
    import copy
    out=copy.deepcopy(ledger)
    audit={}
    for x in r['rows']:
        if x['issuer'] in audit:raise ValueError('duplicate audit issuer')
        audit[x['issuer']]=x
    if set(audit)!={v['issuer'] for v in ledger['rows']}:raise ValueError('audit coverage mismatch')
    for row in out['rows']:
        x=audit[row['issuer']]
        if x['tickers']!=row['tickers'] or x['period']!=row['effective_period']:raise ValueError('audit row identity/date conflict')
        row['current_reporting_scope']=dict(status=x['status'],assessment=x.get('assessment'),source_ref=x.get('ref'),blocker=x.get('blocker'))
        row['scope_next_action']=x.get('next_action') if x['status']=='assessed' else 'resolve_reporting_scope_source_blocker'
        if row['primary_numeric'] and row['scope_next_action']:
            row['next_action_before_scope_review']=row['next_action']
            row['next_action']=row['scope_next_action']
    out['summary']['reporting_basis_audit']=r['summary']
    out['summary']['next_actions_with_scope']=dict(Counter(v['next_action'] for v in out['rows']))
    out['scope_audit_source_sha256']=r.get('ledger_sha256')
    return out

def main():
    p=argparse.ArgumentParser()
    for k in ('state','coverage','ledger','output','data'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cache',type=Path)
    p.add_argument('--workers',type=int,default=4);p.add_argument('--reviewed-ledger',type=Path)
    a=p.parse_args()
    if not 1<=a.workers<=5:raise ValueError('worker bound')
    sh,state=hash_file(a.state);ch,coverage=hash_file(a.coverage);lh,ledger=hash_file(a.ledger)
    if sh!=coverage['state_sha256'] or sh!=ledger['state_sha256'] or ch!=ledger['coverage_sha256']:raise ValueError('ledger snapshot hash mismatch')
    r=report(state,coverage,ledger,a.as_of,a.data,a.local_archive_dir,a.cache,a.workers);r.update(ledger_sha256=lh,state_sha256=sh,coverage_sha256=ch)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,default=str)+'\n')
    if a.reviewed_ledger:
        o=overlay(ledger,r);o['reporting_basis_artifact_sha256']=sha256(a.output.read_bytes()).hexdigest();a.reviewed_ledger.write_text(json.dumps(o,ensure_ascii=False,indent=2,default=str)+'\n')
    print('HELD REPORTING BASIS',r['summary']);print('REPORTING SCOPE ALERTS',[(x['ticker'],x.get('assessment',{}).get('basis'),x.get('assessment',{}).get('review'),x.get('blocker')) for x in r['rows'] if x.get('next_action') or x['status']=='blocked'])
if __name__=='__main__':main()
