"""Financial-sector historical input diagnostics; no corporate FCF or orders."""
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
from .fresh_primary_sources import page, number, units, get_raw
from .grid_valuation_inputs import ordered, string
from ..cashflows.ocr_cashflow_review import read_page, MODEL_SHA, parse_amount_tokens
from ..cashflows.statements import normalized, unpack_pdf
CATALOG=Path(__file__).with_name('held_financial_sector_catalog.json')

def nrow(text,l,scale):
    if l.get('section'):
        s=l['section']
        if text.count(s)!=1:raise ValueError('ambiguous section '+s)
        text=text.split(s,1)[1]
        # Profit attribution ends at the next comprehensive income heading.
        text='\n'.join(text.splitlines()[:5])
    matches=[]
    for line in text.splitlines():
        p=re.split(r'\s{2,}',line.strip())
        if len(p)<2 or normalized(p[0])!=normalized(l['label']):continue
        vals=p[1:]; n=l['n']; expected=n+n//2 if l['percent'] else n
        if len(vals)==expected+1 and re.fullmatch(r'\d{1,2}(?:[, ]+\d{1,2})*',vals[0]):vals=vals[1:]
        if len(vals)!=expected:raise ValueError('row width '+l['label'])
        if l['percent']:
            if not all(re.fullmatch(r'[-+]?\d[\d ,]*%|н.п.',vals[i]) for i in range(2,len(vals),3)):raise ValueError('percent columns')
            vals=[x for i,x in enumerate(vals) if i%3!=2]
        matches.append([number(vals[i],scale)*D(10)**(scale-6) for i in l['indices']])
    if len(matches)!=1:raise ValueError('missing/ambiguous '+l['label'])
    return matches[0]

def ocr_rows(tsv,sp,l):
    w,h,rows=ordered(tsv);head=string(x for r in rows for x in r if x['y']<h*.20)
    # Report identity, period and currency are independently visible on each render.
    if sp['identity'] not in head or 'консолидированн' not in head or not units(head,sp['scale']):raise ValueError('OCR identity/currency')
    yr=int(sp['period'][:4]);month=sp['period'][5:7];ending={'06':'30 июня','09':'30 сентября'}[month]
    if ending not in head or str(yr) not in head or str(yr-1) not in head:raise ValueError('OCR dates')
    if l['kind']=='profit' and not re.search(r'отчет о прибыля|отчет о прибыли',head):raise ValueError('profit heading')
    if l['kind']=='balance' and 'финансовом положении' not in head:raise ValueError('balance heading')
    bounds=l['bounds'];parsed=[];found=defaultdict(list)
    for r in rows:
        nums=[v for v in r if bounds[0]<=v['x']/w<bounds[-1] and re.fullmatch(r'[()\d]+|[-—–]',v['text'])]
        label=string(v for v in r if v not in nums)
        label=re.sub(r'\s+\d{1,2}$','',label) if nums else label
        label=re.sub(r'^\s*(?:\d{1,2}(?:[, ]+\d{1,2})*\s+)?[\s\-—\'’]*','',label).strip(' .:|')
        # The MGKL scan has a dark binding margin: only known short glyph noise
        # can precede the exact page-specific label, never a different phrase.
        if sp['ticker']=='MGKL':label=re.sub(r'^(?:ра|в|а|т|п|ки|\||\[|\]|-)+\s+','',label).strip(' |:[]')
        cols=[]
        for a,b in zip(bounds,bounds[1:]):
            v=[x for x in nums if a<=x['x']/w<b]
            try:
                cols.append(0 if len(v)==1 and v[0]['text'] in ('-','—','–') and v[0]['conf']>=55 else parse_amount_tokens(v))
            except ValueError:cols.append(None)
        vals=cols if None not in cols else None
        parsed.append((label,vals))
    for i,(label,v) in enumerate(parsed):
        for chunk in ([parsed[i]],parsed[i:i+2] if i+1<len(parsed) else []):
            if not chunk or (len(chunk)>1 and not all(x[0] for x in chunk)):continue
            label=' '.join(x[0] for x in chunk).strip()
            for k,expected in l['rows'].items():
                if label!=expected:continue
                vv=[x[1] for x in chunk if x[1] is not None]
                found[k].append(vv[0] if len(vv)==1 else None)
    if set(found)!=set(l['rows']):raise ValueError('OCR missing rows '+str(sorted(set(l['rows'])-set(found))))
    result={}
    for k,v in found.items():
        expected=2 if k=='equity_pair' else 1
        if len(v)!=expected or any(x is None for x in v):raise ValueError('ambiguous OCR '+k)
        if k=='equity_pair':
            result['owner_equity']=[D(x)*D(10)**(sp['scale']-6) for x in v[0]]
            result['total_equity']=[D(x)*D(10)**(sp['scale']-6) for x in v[1]]
        else:result[k]=[D(x)*D(10)**(sp['scale']-6) for x in v[0][:2]]
    return result

def validate(r,ticker):
    tol=D(100) if ticker in ('T','VTBR') else D(0)
    for i in range(2):
        if abs(r['group_profit'][i]-r['owner_profit'][i]-r['minority_profit'][i])>tol:raise ValueError('profit attribution')
        if abs(r['total_equity'][i]-r['owner_equity'][i]-r['minority_equity'][i])>tol:raise ValueError('equity attribution')
        if 'assets' in r and abs(r['assets'][i]-r['liabilities'][i]-r['total_equity'][i])>tol:raise ValueError('balance identity')
        if 'continuing_profit' in r and r['continuing_profit'][i]+r['discontinued_profit'][i]!=r['group_profit'][i]:raise ValueError('continuing profit bridge')
    return r
def reviewed_mbnk_prior(f):
    # Called only after exact PDF/source revision validation. 600-DPI
    # visual inspection of page 3 confirmed 9466/9460/6, not OCR 9465/9450.
    if f['group_profit'][1] not in (D(9465),D(9466)) or f['owner_profit'][1] not in (D(9450),D(9460)) or f['minority_profit'][1]!=D(6):raise ValueError('unexpected OCR prior cell revision')
    f['group_profit'][1]=D(9466);f['owner_profit'][1]=D(9460)
    return f

def extract(raw,s,data):
    if sha256(raw).hexdigest()!=s['raw_sha256']:raise ValueError('archive hash')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=s['pdf_sha256']:raise ValueError('PDF hash')
    intro=subprocess.run(['pdftotext','-layout','-f','1','-l','14','-','-'],input=pdf,capture_output=True,check=True,timeout=18).stdout.decode()
    if s['ticker']!='MGKL' and (s['identity'] not in normalized(intro) or 'консолидированн' not in normalized(intro)):raise ValueError('issuer/scope')
    f={}
    if s.get('native'):
        pages={n:page(pdf,n) for n in {v['page'] for v in s['native'].values()}}
        for k,l in s['native'].items():
            if not units(pages[l['page']],s['scale']) and not (s['ticker']=='T' and l['page']==80 and 'в млрд руб.' in normalized(pages[80]) and '30 сентября 2026 года' in normalized(pages[80])):raise ValueError('native units '+str(l['page']))
            f[k]=nrow(pages[l['page']],l,s['scale'])
        for k in ('owner_equity','minority_equity','total_equity','perpetual'):
            if k+'_begin' in f:f[k][1]=f.pop(k+'_begin')[0]
    if s.get('ocr'):
        if not data or sha256((data/'rus.traineddata').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('OCR model hash')
        with TemporaryDirectory() as td:
            d=Path(td);p=d/'report.pdf';p.write_bytes(pdf)
            for n,l in s['ocr'].items():
                a,b=[ocr_rows(read_page(p,data,d,int(n),dpi),s,l) for dpi in l['dpi']]
                if s['ticker']=='MBNK' and n=='3':
                    a=reviewed_mbnk_prior(a);b=reviewed_mbnk_prior(b)
                if a!=b:raise ValueError('OCR mismatch/page '+n)
                f.update(a)
    validate(f,s['ticker'])
    if s['ticker']=='MBNK':
        cap=normalized(page(pdf,64))
        ratios=re.findall(r'требованиями цб рф составлял (\d+,\d+)% и (\d+,\d+)% соответственно',cap)
        if len(ratios)!=1 or 'н1.0' not in cap:raise ValueError('bank-level capital ratio')
        f['cbr_bank_n1_0_pct']=[D(x.replace(',','.')) for x in ratios[0]]
    if s['ticker']=='VTBR':
        cap=page(pdf,43);labels=[l for l in cap.splitlines() if normalized(l).startswith('норматив достаточности собственных средств банковской группы (н20.0)')]
        if len(labels)!=1:raise ValueError('group regulatory ratio')
        ratios=re.findall(r'\d+,\d+%',labels[0])
        if len(ratios)!=2:raise ValueError('group regulatory ratio width')
        f['cbr_group_n20_0_pct']=[D(x.rstrip('%').replace(',','.')) for x in ratios]
    if s['ticker']=='T':
        cap=normalized(page(pdf,80))
        m=re.findall(r'группы \(н20.0\) установлено в размере (\d+,\d+)% на 30 сентября 2026 года с учетом всех надбавок \(31 декабря 2025 года: (\d+,\d+)%\)',cap)
        if len(m)!=1:raise ValueError('regulatory minimum scope')
        f['cbr_group_minimum_n20_0_pct']=[D(x.replace(',','.')) for x in m[0]]
        basel=re.findall(r'итого коэффициент достаточности капитала \(итого капитал/итого активы, взвешенные с учетом риска\) % (\d+,\d+)% (\d+,\d+)%',cap)
        if len(basel)!=1 or any(abs(a/c*100-D(b.replace(',','.')))>D('.05') for a,c,b in zip(f['basel_total_capital'],f['basel_rwa'],basel[0])):raise ValueError('Basel ratio bridge')
    return f

def report(state,cutoff,data,local=None,cache=None):
    if cache:cache.mkdir(parents=True,exist_ok=True)
    specs=json.loads(CATALOG.read_text())
    def one(s):
        out={k:s[k] for k in ('id','ticker','issuer','period','url','raw_sha256','pdf_sha256')}
        out.update(status='blocked',approved=False,eligible=False,valuation_packet_ready=False)
        try:
            if cutoff<date(2026,12,25):raise ValueError('future review')
            if 'key' in s:
                a=state['progress'][s['key']]
                if a['issuer']!=s['issuer'] or a['ticker']!=s['ticker'] or a['source']['sha256']!=s['raw_sha256'] or a['pdf_sha256']!=s['pdf_sha256'] or a['source']['url']!=s['url'] or a['approved'] is not False or a['eligible'] is not False or a.get('ifrs_indicator') is not True:raise ValueError('archive identity/revision')
                if (a['year'],a['months'])!=tuple(map(int,s['period'][:7].split('-'))) or date.fromisoformat(a['source']['retrieved_at'][:10])>cutoff:raise ValueError('archive date')
            elif date.fromisoformat(s['posted'])>cutoff:raise ValueError('posting date')
            if s['period']!='2025-12-31':
                if not 0<=(cutoff-date.fromisoformat(s['period'])).days<=210:raise ValueError('stale period')
                if any(r['issuer']==s['issuer'] and (r['year'],r['months'])>tuple(map(int,s['period'][:7].split('-'))) for r in state['progress'].values()):raise ValueError('newer archive period')
            raw=(local/(s['id']+'.raw')).read_bytes() if local else get_raw(s,None,cache)
            out['fields_rub_million']=extract(raw,s,data);out['status']='historical_financial_inputs'
            if s['ticker']=='MBNK':out['prior_cell_provenance']='exact PDF page 3 reviewed visually; OCR 9465/9450 corrected to 9466/9460'
        except (ValueError,TypeError,KeyError,OSError,ArithmeticError,subprocess.SubprocessError) as e:out['blocker']=str(e)[:200]
        return out
    with ThreadPoolExecutor(max_workers=2) as pool: docs=list(pool.map(one,specs))
    issuers=[]
    for ticker in ('DOMRF','MBNK','T','VTBR','SFIN','MGKL'):
        good=[d for d in docs if d['ticker']==ticker and d['status']=='historical_financial_inputs']
        current=next((d for d in good if d['period']!='2025-12-31'),None);annual=next((d for d in good if d['period']=='2025-12-31'),None)
        r=dict(ticker=ticker,status='blocked',approved=False,eligible=False,valuation_packet_ready=False,route='bank_group' if ticker in ('DOMRF','MBNK','T','VTBR') else 'holding_or_mixed_financial')
        if current:
            b=current['fields_rub_million'];r.update(issuer=current['issuer'],period=current['period'],fields_rub_million=b,status='historical_financial_inputs',balance_comparison_date='2025-12-31',earnings_comparison_period=current['period'].replace('2026','2025'))
            if annual:
                a=annual['fields_rub_million']
                if any(a[k][0]!=b[k][1] for k in ('owner_equity','total_equity','minority_equity')):r['ttm_blocker']='balance bridge'
                else:r['historical_ttm_rub_million']={k:a[k][0]+b[k][0]-b[k][1] for k in ('group_profit','owner_profit','net_interest')}
            if 'perpetual' in b:r['owner_equity_ex_perpetual_rub_million']=[a-c for a,c in zip(b['owner_equity'],b['perpetual'])]
            if 'basel_total_capital' in b:r['basel_total_capital_ratio_pct']=[a/c*100 for a,c in zip(b['basel_total_capital'],b['basel_rwa'])]
        r['limitations']={'DOMRF':['group summary statements; regulatory capital and normalized earnings not yet independently verified'],'MBNK':['bank-level CBR regulatory capital not accounting equity; perpetual equity is separate; prior cells visually reconciled'],'T':['9M comparative presentation changed; shareholder earnings distinct from group profit; Basel III ratio distinct from CBR N20.0'],'VTBR':['H1 full available source only, later Q3 release not merged; perpetual and preferred classes need isolation'],'SFIN':['discontinued business and associate impairment; no corporate FCF or bank capital ratio; need current holding NAV'],'MGKL':['mixed pawn/resale/metals business, not bank; planned change in perimeter; no FCF or pure bank valuation']}[ticker]
        issuers.append(r)
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),currency='RUB',unit='million except explicitly named pct fields',documents=docs,issuers=issuers,verified_valuations=0,limitations=['historical inputs only, no normalized ROE or fair price','regulatory capital, group equity and common equity may differ'])
def main():
    p=argparse.ArgumentParser()
    for k in ('state','output','data'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cache',type=Path)
    a=p.parse_args();r=report(json.loads(a.state.read_text()),a.as_of,a.data,a.local_archive_dir,a.cache)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,default=str)+'\n')
    print('HELD FINANCIAL SECTOR',[(d['ticker'],d['period'],d['status'],d.get('blocker')) for d in r['documents']])
if __name__=='__main__':main()
