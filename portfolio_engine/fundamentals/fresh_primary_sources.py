"""Fresh primary source recovery of held issuers, exact revisions only; research diagnostics."""
import argparse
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

from ..cashflows.statements import unpack_pdf, normalized
from ..cashflows.ocr_cashflow_review import MODEL_SHA
from .manual_filing_report import require_paper

CATALOG=Path(__file__).with_name('fresh_primary_catalog_2026_12_25.json')

def page(pdf,n):
    r=subprocess.run(['pdftotext','-layout','-f',str(n),'-l',str(n),'-','-'],input=pdf,capture_output=True,check=True,timeout=12)
    return r.stdout.decode('utf8').replace('\xa0',' ')
def number(s,scale):
    if s in ('-','—','–'):return D(0)
    pattern=r'\d{1,3}(?: \d{3})*(?:,\d+)?' if scale==9 else r'\d{1,3}(?:[ ,]\d{3})*'
    if not re.fullmatch(r'(?:\('+pattern+r'\)|'+pattern+r')',s):raise ValueError('invalid numerical cell')
    return D(s.replace(' ','').replace(',','.' if scale==9 else '').replace('(','-').replace(')',''))

def cells(text,m,scale):
    lines=text.splitlines();matches=[]
    for i,line in enumerate(lines):
        c=re.split(r'\s{2,}',line.strip())
        if len(c)<2 or normalized(c[0])!=normalized(m['label']):continue
        if m['prior_line'] and (not i or normalized(lines[i-1])!=normalized(m['prior_line'])):continue
        values=c[1:];n=m['n'];expected=n+n//2 if m['percentage_columns'] else n
        if len(values)==expected+1 and re.fullmatch(r'\d{1,2}(?:[, ]+\d{1,2})*|[-—–]',values[0]):values=values[1:]
        if len(values)!=expected:raise ValueError('ambiguous width '+m['label'])
        if m['percentage_columns']:
            if not all(re.fullmatch(r'[-+]?\d[\d ,]*%|н.п.',values[j]) for j in (2,5)):raise ValueError('percentage layout')
            values=[v for j,v in enumerate(values) if j not in (2,5)]
        values=[number(v,scale) for v in values]
        matches.append([values[i] for i in m['indices']])
    if len(matches)!=1:raise ValueError('ambiguous or missing row '+m['label'])
    return matches[0]
def units(text,scale):
    h=normalized(text)[:600]
    p={3:r'тыс\.?\s*руб|тысячах (?:российских )?руб',6:r'млн\.?\s*(?:российских )?руб|миллионах (?:российских )?руб',9:r'млрд\.?\s*(?:российских )?руб|миллиардах (?:российских )?руб'}[scale]
    return re.search(p,h) is not None

def identity_check(text,s):
    t=normalized(text)
    if s['identity'] not in t or 'консолидированн' not in t:raise ValueError('issuer/scope missing')
    ending=s['period']
    pattern={'2026-06-30':r'30 июня 2026','2026-09-30':r'30 сентября 2026','2025-12-31':r'2025 год'}[ending]
    if not re.search(pattern,t):raise ValueError('period missing')
    if not re.search(r'мсфо|международн\w+ стандарт\w+ финансовой отчетности|ifrs',t):raise ValueError('IFRS basis missing')

def partial_identity(pdf,s,data):
    if data is None or sha256((data/'rus.traineddata').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('Russian OCR model unavailable')
    with TemporaryDirectory() as td:
        d=Path(td);p=d/'report.pdf';p.write_bytes(pdf)
        for dpi in (180,240):
            prefix=d/str(dpi)
            subprocess.run(['pdftoppm','-f','1','-l','1','-r',str(dpi),'-png',str(p),str(prefix)],capture_output=True,timeout=15,check=True)
            out=subprocess.run(['tesseract',str(prefix)+'-1.png','stdout','--tessdata-dir',str(data),'-l','rus','--psm','6'],capture_output=True,timeout=20,check=True)
            t=out.stdout.decode('utf8')
            identity_check(t,s)
            if 'сопроводительная информация' not in normalized(t) or 'раскрытии финансовой информации в представленном объеме' not in normalized(t):
                raise ValueError('partial disclosure header missing')

def extract(raw,s,data):
    if sha256(raw).hexdigest()!=s['raw_sha256']:raise ValueError('source revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=s['pdf_sha256']:raise ValueError('PDF revision')
    if s['partial']:
        partial_identity(pdf,s,data);return {}
    intro=subprocess.run(['pdftotext','-layout','-f','1','-l','14','-','-'],input=pdf,capture_output=True,check=True,timeout=18).stdout.decode('utf8')
    identity_check(intro,s)
    pages={n:page(pdf,n) for n in {v['page'] for v in s['fields'].values()}}
    result={}
    for k,m in s['fields'].items():
        p=pages[m['page']]
        if not units(p,s['scale']):raise ValueError('currency/scale page '+str(m['page']))
        result[k]=cells(p,m,s['scale'])
        if ('purchase' in k or k=='rnd') and any(v>0 for v in result[k]):raise ValueError('purchase sign')
    if s['ticker']=='VTBR':
        for i in range(2):
            if result['group_profit'][i]!=result['parent_profit'][i]+result['minority_profit'][i]:raise ValueError('bank profit bridge')
    return result

def get_raw(s,local,cache):
    if local:return (local/(s['ticker']+'.raw')).read_bytes()
    p=cache/(s['raw_sha256']+'.raw') if cache else None
    if p and p.exists():return p.read_bytes()
    with urlopen(s['url'],timeout=25) as r:
        if r.geturl()!=s['url']:raise ValueError('unexpected redirect')
        b=r.read(30_000_001)
    if len(b)>30_000_000 or sha256(b).hexdigest()!=s['raw_sha256']:raise ValueError('source revision/size')
    if p:p.write_bytes(b)
    return b

def report(state,paper,cutoff,local,cache,data):
    require_paper(paper)
    if date.fromisoformat(paper['observed_at'][:10])>cutoff:raise ValueError('future paper')
    catalog=json.loads(CATALOG.read_text());held={p.get('issuer') for p in paper['book']['positions'].values()}
    if cache:cache.mkdir(parents=True,exist_ok=True)
    def one(s):
        out={k:s[k] for k in ('ticker','issuer','period','url','listing','posted','reviewed','raw_sha256','pdf_sha256','scale','currency','partial')}
        out.update(status='blocked',approved=False,eligible=False,valuation_packet_ready=False)
        try:
            if date.fromisoformat(s['reviewed'])>cutoff or (s['posted'] and not date.fromisoformat(s['period'])<=date.fromisoformat(s['posted'])<=cutoff):raise ValueError('date')
            if s['ticker']!='YDEXFY' and not 0<=(cutoff-date.fromisoformat(s['period'])).days<=210:raise ValueError('stale period')
            if s['ticker']!='YDEXFY' and any(r.get('issuer')==s['issuer'] and (r['year'],r['months'])>tuple(map(int,s['period'][:7].split('-'))) for r in state['progress'].values()):raise ValueError('newer archive period available')
            out['fields']=extract(get_raw(s,local,cache),s,data)
            out['status']='primary_partial_disclosure_only' if s['partial'] else 'primary_historical_fields_only'
            if s['ticker'] in ('VTBR','YDEX'):out['limitations']=['newer quarterly release exists; full available statement for 6M']
            elif s['partial']:out['limitations']=['issuer-selected abridged information; two OCR renders confirmed disclosure identity only; no numeric fields']
        except (ValueError,TypeError,KeyError,OSError,ArithmeticError,subprocess.SubprocessError) as e:out['blocker']=str(e)[:160]
        return out
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows=list(pool.map(one,[s for s in catalog if s['issuer'] in held]))
    y={r['ticker']:r for r in rows if r['status']=='primary_historical_fields_only'}
    if 'YDEX' in y and 'YDEXFY' in y:
        a=y['YDEXFY']['fields'];b=y['YDEX']['fields']
        vals={k:a[k][0]+b[k][0]-b[k][1] for k in ('revenue','operating_profit','owner_profit','cfo','purchases')}
        vals['cfo_less_purchases']=vals['cfo']+vals['purchases']
        y['YDEX']['historical_ttm']=vals
        y['YDEX']['limitations']+=['not normalized profit: one-off items and business perimeter still require review','CFO less purchase rows is not FCFF']
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),rows=rows,
                historical_only=True,verified_valuations=0,limitations=['exact source revisions; fresh period not a verified current valuation','source status kept independent from approved archives'])
def main():
    p=argparse.ArgumentParser()
    for k in ('state','paper','output'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cache',type=Path);p.add_argument('--data',type=Path)
    a=p.parse_args();r=report(json.loads(a.state.read_text()),json.loads(a.paper.read_text()),a.as_of,a.local_archive_dir,a.cache,a.data)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,default=str)+'\n')
    print('FRESH PRIMARY SOURCES',[(x['ticker'],x['status'],x.get('blocker')) for x in r['rows']],flush=True)
if __name__=='__main__':main()
