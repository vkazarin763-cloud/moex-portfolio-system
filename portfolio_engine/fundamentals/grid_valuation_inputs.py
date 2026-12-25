"""Read-only valuation input inventory: original grid filings and CBR curve.
Two OCR renders + balance reconciliation; never constructs an approved valuation packet.
"""
import argparse
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal as D
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
from calendar import monthrange
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from ..cashflows.ocr_cashflow_review import (
    read_tsv, read_page, run_command, parse_amount_tokens, fetch, MODEL_SHA,
)
from ..cashflows.statements import unpack_pdf, normalized
from .manual_filing_report import DEFAULT_EVIDENCE, review
from .valuation_quality import fields

GRID={'MRKP':'INN:5260200603','MRKU':'INN:6671163413'}
PUBLIC_EVIDENCE=Path(__file__).with_name('grid_public_source_evidence_2026_12_25.json')
PATTERNS={
 'cash':r'денежные средства и их эквиваленты',
 'assets':r'итого активы', 'equity':r'итого капитал',
 'liabilities':r'итого обязательства', 'liabs_equity':r'итого капитал и обязательства',
 'minority_book':r'неконтролирующие доли участия',
 'parent_equity':r'итого капитал, причитающийся собственникам компании',
 'borrow_long':r'долгосрочные заемные средства',
 'borrow_short':r'краткосрочные заемные средства и краткосрочная часть долгосрочных заемных средств',
 'outstanding_start':r'в обращении на начало периода(?: \(шт\.\))?',
 'outstanding_end':r'в обращении на конец (?:отчетного )?периода и полностью оплаченные(?: \(шт\.\))?',
 'owner_dividends_paid':r'дивиденды,? выплаченные(?: собственникам компании)?',
}
BALANCE=set(PATTERNS)-{'outstanding_start','outstanding_end','owner_dividends_paid'}
CORE={'cash','assets','equity','liabilities','liabs_equity','borrow_long','borrow_short'}
ENDINGS={3:'31 марта',6:'30 июня',9:'30 сентября'}


def ordered(tsv):
    width,height,words=read_tsv(tsv);lines=defaultdict(list)
    for w in words:lines[w['line']].append(w)
    return width,height,[sorted(r,key=lambda w:w['x']) for r in lines.values()]


def string(words):return normalized(' '.join(w['text'] for w in words))


def label(row,width):return string(w for w in row if w['x']<width*.55).strip(' :')


def spans(row,width):
    return ([w for w in row if width*.59<=w['x']<width*.78], [w for w in row if w['x']>=width*.78])


def pair(row,width):
    left,right=spans(row,width)
    if not left or not right:return None
    try:return (parse_amount_tokens(left),parse_amount_tokens(right))
    except ValueError:return None


def column_years(rows,width,year):
    words=[w for row in rows for w in row]
    actual=[]
    for y in (year,year-1):
        found=[w for w in words if w['text']==str(y) and w['conf']>=65 and w['x']>width*.5]
        if len(found)!=1:return False
        actual.append(found[0]['x'])
    return width*.59<actual[0]<width*.78<=actual[1]<width*.98


def identify(rows,width,height,name):
    text=string(w for row in rows for w in row if w['y']<height*.13)
    return ' '+normalized(name)+' ' in ' '+re.sub(r'[^а-яa-z0-9 ]',' ',text)+' '


def field_rows(rows,width,names):
    found=defaultdict(list)
    for i,r in enumerate(rows):
        for chunk in ([r], [r,rows[i+1]] if i+1<len(rows) else []):
            if not chunk:continue
            combined=' '.join(label(x,width) for x in chunk).strip()
            for k in names:
                if not re.fullmatch(PATTERNS[k],combined):continue
                candidates=[pair(x,width) for x in chunk]
                candidates=[v for v in candidates if v is not None]
                if len(candidates)!=1:
                    found[k].append(None);continue
                vals=candidates[0]
                if min(vals)<0 and k!='owner_dividends_paid':found[k].append(None);continue
                if k=='owner_dividends_paid' and max(vals)>0:found[k].append(None);continue
                found[k].append(dict(value=vals[0],prior=vals[1],label=combined))
    return {k:v[0] for k,v in found.items() if len(v)==1 and v[0] is not None}


def balance_page(tsv,name,year,months,retry=None):
    width,height,rows=ordered(tsv)
    head=[r for r in rows if max(w['y'] for w in r)<height*.26]
    top=string(w for r in head for w in r)
    if (not identify(rows,width,height,name) or 'консолидированный отчет о финансовом положении' not in top
        or 'в тысячах российских рублей' not in top or ENDINGS[months] not in top or '31 декабря' not in top
        or not column_years(head,width,year)):
        return {}
    result=field_rows(rows,width,BALANCE)
    if retry and 'borrow_short' not in result:
        headings=[i for i,r in enumerate(rows) if label(r,width)=='краткосрочные обязательства']
        if len(headings)==1 and headings[0]+1<len(rows):
            i=headings[0];y0=max(w['y']+w['height']/2 for w in rows[i]);y1=min(w['y']-w['height']/2 for w in rows[i+1]);
            # Missing line can be in a verified gap between two recognised rows.
            if height*.015<y1-y0<height*.07:
                crop=retry(width,y0,y1)
                _,_,gap=ordered(crop)
                recovered=field_rows(gap,width,{'borrow_short'})
                result.update(recovered)
    return result


def note_page(tsv,name,year,months):
    width,height,rows=ordered(tsv)
    if not identify(rows,width,height,name):return {}
    text=string(w for row in rows for w in row)
    if not ('уставный капитал' in text and 'обыкновенные акции' in text and 'в тысячах российских рублей' in text):return {}
    anchors=[i for i,r in enumerate(rows) if string(r)=='обыкновенные акции']
    result={}
    for i in anchors:
        hdr=rows[i+1:i+4];h=string(w for r in hdr for w in r)
        if ENDINGS[months] in h and '31 декабря' in h and column_years(hdr,width,year):
            a=field_rows(rows[i+1:i+10],width,{'outstanding_start','outstanding_end'})
            if result:raise ValueError('duplicate ordinary share tables')
            result=a
    # Restrict to exact dated prose and explicitly denominated amounts, not all cash.
    pattern=(r'денежные средства целевого назначения на счетах управления федерального казначейства по\s*состоянию на '
             +ENDINGS[months]+rf' {year} года составили (\d[\d ]*) тыс\. руб\.?[,.]? \(на 31 декабря {year-1} года:? (\d[\d ]*) тыс\. руб\.')
    matches=list(re.finditer(pattern,text))
    if len(matches)==1:
        result['restricted_cash']=dict(value=int(matches[0][1].replace(' ','')),prior=int(matches[0][2].replace(' ','')),label='денежные средства целевого назначения')
    return result


def dividend_page(tsv,name,year,months):
    width,height,rows=ordered(tsv);head=[r for r in rows if max(w['y'] for w in r)<height*.26];top=string(w for r in head for w in r)
    if (not identify(rows,width,height,name) or not re.search(r'консолидированный отчет о движении денежных (?:средств|средетв)',top)
        or 'в тысячах российских рублей' not in top or ENDINGS[months] not in top or not column_years(head,width,year)):
        return {}
    return field_rows(rows,width,{'owner_dividends_paid'})


def reconcile(a,b,c=None):
    # Two equal renders required; a third may resolve a missing reading, never a conflict.
    passes=[a,b]+([c] if c is not None else [])
    agreed={}
    for k in set().union(*(p.keys() for p in passes)):
        readings=[p[k] for p in passes if k in p]
        if len(readings)>=2 and all(r==readings[0] for r in readings):agreed[k]=readings[0]
    if not CORE<=agreed.keys():return agreed,'incomplete_balance'
    for col in ('value','prior'):
        z={k:v[col] for k,v in agreed.items()}
        if abs(z['assets']-z['equity']-z['liabilities'])>1 or z['assets']!=z['liabs_equity']:
            return {},'balance_identity_conflict'
        if 'parent_equity' in z and 'minority_book' in z and abs(z['equity']-z['parent_equity']-z['minority_book'])>1:
            return {},'minority_identity_conflict'
        if not 0<=z['borrow_long']+z['borrow_short']<=z['liabilities'] or not 0<=z['cash']<=z['assets']:
            return {},'balance_range_conflict'
    if agreed.get('restricted_cash',{}).get('value',0)>agreed['cash']['value']:
        return {},'restricted_cash_conflict'
    return agreed,'balanced_candidate'


def discover(pdf,data,root,first,last,crop=False):
    prefix=root/f'd{first}'
    args=['pdftoppm','-gray','-scale-to','1300','-f',str(first),'-l',str(last)]
    if crop:args+=['-W','1300','-H','255']
    run_command(args+[str(pdf),str(prefix)],60)
    paths=sorted(root.glob(f'd{first}-*.pgm'))
    if not paths:return {}
    listing=root/f'd{first}.txt';listing.write_text(''.join(f'{x}\n' for x in paths))
    texts=run_command(['tesseract',str(listing),'stdout','--tessdata-dir',str(data),'-l','rus','--psm','6'],90).decode().split('\f')
    if len(texts)==len(paths)+1 and not texts[-1].strip():texts.pop()
    if len(texts)!=len(paths):raise ValueError('page alignment')
    return {int(p.stem.split('-')[-1]):normalized(t) for p,t in zip(paths,texts)}


def pass_data(pdf,data,root,balance_pages,notes,divs,name,year,months,dpi):
    found=defaultdict(list)
    def add(d,page):
        for k,v in d.items():found[k].append(dict(v,page=page))
    for page in balance_pages:
        def retry(width,y0,y1):
            prefix=root/f'gap-{page}-{dpi}'
            run_command(['pdftoppm','-gray','-r',str(dpi),'-f',str(page),'-l',str(page),'-singlefile','-x','0','-y',str(int(y0)),'-W',str(width),'-H',str(int(y1-y0)),str(pdf),str(prefix)],20)
            out=root/f'g-{page}-{dpi}'
            run_command(['tesseract',str(prefix)+'.pgm',str(out),'--tessdata-dir',str(data),'-l','rus','--psm','6','-c','tessedit_create_tsv=1'],20)
            return out.with_suffix('.tsv').read_text()
        add(balance_page(read_page(pdf,data,root,page,dpi),name,year,months,retry),page)
    for page in notes:add(note_page(read_page(pdf,data,root,page,dpi),name,year,months),page)
    for page in divs:add(dividend_page(read_page(pdf,data,root,page,dpi),name,year,months),page)
    return {k:v[0] for k,v in found.items() if len(v)==1}


def extract(raw,record,name,data):
    seen=record['source'];digest=sha256(raw).hexdigest()
    if digest!=seen['sha256']:raise ValueError('archive revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=record['pdf_sha256']:raise ValueError('PDF revision')
    if sha256((data/'rus.traineddata').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('OCR model revision')
    year,months=record['year'],record['months']
    if months not in ENDINGS:raise ValueError('interim only')
    with TemporaryDirectory() as d:
        root=Path(d);path=root/'report.pdf';path.write_bytes(pdf)
        headers=discover(path,data,root,1,16,True)
        balance=[i for i,t in headers.items() if re.search(r'отчет.{0,12}финансовом поло',t) and 'содержание' not in t]
        cashflow=[i for i,t in headers.items() if re.search(r'отчет.{0,50}денежн[ыи]х сред',t) and 'содержание' not in t]
        # Include adjacent pages only if their full title independently passes.
        balance=sorted({n for p in balance for n in (p,p+1) if n in headers})
        divs=sorted({n for p in cashflow for n in (p,p+1) if n in headers})
        note_text=discover(path,data,root,16,32)
        notes=[i for i,t in note_text.items() if 'уставный капитал' in t and 'обыкновенные акции' in t and re.search(r'в обращени[ий] на конец',t)]
        if not balance or len(balance)>6 or len(notes)>3 or len(divs)>8:raise ValueError('ambiguous page discovery')
        a=pass_data(path,data,root,balance,notes,divs,name,year,months,200)
        b=pass_data(path,data,root,balance,notes,divs,name,year,months,300)
        rescue={}
        # A third, fixed resolution is only used on note pages when a reading is missing.
        if any(k not in a or k not in b for k in ('outstanding_end','restricted_cash')):
            rescue=pass_data(path,data,root,[],notes,[],name,year,months,225)
        rows,status=reconcile(a,b,rescue)
        return dict(status=status,fields=rows,unmatched=sorted((set(a)|set(b)|set(rescue))-rows.keys()),balance_pages=balance,note_pages=notes,cashflow_pages=divs)


class TableRows(HTMLParser):
    def __init__(self):super().__init__();self.rows=[];self.row=[];self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=='tr':self.row=[]
        elif tag in ('td','th'):self.cell=[]
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.cell is not None:self.row.append(normalized(' '.join(self.cell)));self.cell=None
        elif tag=='tr' and self.row:self.rows.append(self.row);self.row=[]
    def handle_data(self,data):
        if self.cell is not None:self.cell.append(data)


def cbr_curve(raw,cutoff):
    p=TableRows();p.feed(raw.decode('utf-8-sig'))
    header=['0,25','0,5','0,75','1','2','3','5','7','10','15','20','30']
    heads=[i for i,r in enumerate(p.rows) if r==header]
    if len(heads)!=1 or heads[0]==0 or p.rows[heads[0]-1]!=['дата','срок до погашения, лет']:raise ValueError('CBR curve columns')
    dated={}
    for r in p.rows[heads[0]+1:]:
        if len(r)!=13 or not re.fullmatch(r'\d{2}\.\d{2}\.\d{4}',r[0]):break
        d=datetime.strptime(r[0],'%d.%m.%Y').date()
        if d in dated:raise ValueError('duplicate date')
        if not all(re.fullmatch(r'\d{1,2},\d{2}',v) for v in r[1:]):raise ValueError('CBR curve values')
        dated[d]=D(r[9].replace(',','.'))/100
    eligible=[d for d in dated if d<=cutoff]
    if not eligible:raise ValueError('no dated CBR curve')
    d=max(eligible)
    if (cutoff-d).days>7:raise ValueError('stale CBR curve')
    return dict(observed_date=d.isoformat(),same_day=d==cutoff,ofz10y=str(dated[d]),unit='fraction annualized',sha256=sha256(raw).hexdigest())


def curve_url(cutoff):
    start=cutoff-timedelta(days=7)
    return f'https://www.cbr.ru/hd_base/zcyc_params/?UniDbQuery.Posted=True&UniDbQuery.From={start:%d.%m.%Y}&UniDbQuery.To={cutoff:%d.%m.%Y}'



def linked_publication(state,evidence,cutoff):
    if evidence.get('research_only') is not True or evidence.get('trading_enabled') is not False or date.fromisoformat(evidence['review_date'])>cutoff:
        raise ValueError('publication review metadata')
    out={}
    for row in evidence['filings']:
        r=state['progress'].get(row['key'],{})
        if (row.get('approved') is not False or r.get('issuer')!=row['issuer'] or r.get('ticker')!=row['ticker'] or
            r.get('source',{}).get('sha256')!=row['archive_sha256'] or r.get('pdf_sha256')!=row['pdf_sha256'] or
            r.get('source',{}).get('url','').split('=')[-1]!=row['linked_file_url'].split('=')[-1]):continue
        posted=date.fromisoformat(row['listed_posting_date'])
        if not date(r['year'],r['months'],monthrange(r['year'],r['months'])[1])<=posted<=date.fromisoformat(r['source']['retrieved_at'][:10])<=cutoff:continue
        if row['key'] in out:raise ValueError('duplicate listed posting')
        out[row['key']]=row
    return out


def parse_plan(raw):
    p=TableRows();p.feed(raw.decode('utf-8-sig'))
    heads=[i for i,r in enumerate(p.rows) if len(r)==5 and r[0]=='стоимостные и физические параметры' and all(re.fullmatch(r'20\d{2}',v) for v in r[1:])]
    if len(heads)!=1:raise ValueError('investment plan table')
    i=heads[0];years=list(map(int,p.rows[i][1:]))
    if years!=list(range(years[0],years[0]+4)):raise ValueError('plan years')
    def amounts(prefix):
        matches=[r for r in p.rows[i+1:i+5] if len(r)==5 and r[0].startswith(prefix)]
        if len(matches)!=1:raise ValueError('plan row')
        a=[v.replace(' ','') for v in matches[0][1:]]
        if not all(re.fullmatch(r'\d{1,8}',v) for v in a):raise ValueError('plan numeric format')
        return list(map(int,a))
    f=amounts('объем финансирования, млн руб. с ндс'); c=amounts('объем освоения капитальных вложений, млн руб. без ндс')
    return [dict(year=y,financing_incl_vat_million_rub=v,investment_accrual_ex_vat_million_rub=w) for y,v,w in zip(years,f,c)]

def derive(row,ttm):
    obs=row['fields'];out={}
    if row['status']=='balanced_candidate':
        total=obs['borrow_long']['value']+obs['borrow_short']['value'];cash=obs['cash']['value']
        out.update(reported_borrowings_thousand_rub=total,reported_cash_thousand_rub=cash,unadjusted_borrowings_minus_cash_thousand_rub=total-cash)
        if 'restricted_cash' in obs:
            out['reported_cash_less_targeted_cash_thousand_rub']=cash-obs['restricted_cash']['value']
            out['borrowings_minus_cash_less_targeted_cash_thousand_rub']=total-out['reported_cash_less_targeted_cash_thousand_rub']
        if 'outstanding_end' in obs:
            out['ordinary_shares_at_period_end']=obs['outstanding_end']['value']
            out['change_outstanding_vs_prior_year_end']=obs['outstanding_end']['value']-obs['outstanding_end']['prior']
        if {'outstanding_end','outstanding_start'}<=obs.keys():out['change_outstanding_shares_in_period']=obs['outstanding_end']['value']-obs['outstanding_start']['value']
        if 'owner_dividends_paid' in obs:out['historical_dividends_paid_thousand_rub']=-obs['owner_dividends_paid']['value']
    if ttm:out['historical_ttm_proxy_thousand_rub']=ttm
    return out


def main():
    p=argparse.ArgumentParser()
    for k in ('state','data','output'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cbr-html',type=Path);p.add_argument('--cbr-html-url');p.add_argument('--cache',type=Path)
    args=p.parse_args();state=json.loads(args.state.read_text());today=args.as_of
    old=review(state,json.loads(DEFAULT_EVIDENCE.read_text()),dict(research_only=True,trading_enabled=False,book={'positions':{}}),today)
    ttm={row['issuer']:row['provisional_ttm'] for row in old['reviewed_issuers']}
    u=curve_url(today);curve=None;curve_error=None
    try:
        if args.cbr_html:raw=args.cbr_html.read_bytes()
        else:
            with urlopen(u,timeout=20) as r:raw=r.read(1_000_001)
            if len(raw)>1_000_000:raise ValueError('CBR page limit')
        if args.cbr_html and args.cbr_html_url and not args.cbr_html_url.startswith('https://www.cbr.ru/hd_base/zcyc_params/?'):raise ValueError('invalid local CBR source URL')
        curve=dict(cbr_curve(raw,today),source_url=args.cbr_html_url if args.cbr_html else u,locally_supplied=bool(args.cbr_html))
    except (OSError,ValueError) as e:curve_error=str(e)[:120]
    evidence=json.loads(PUBLIC_EVIDENCE.read_text());postings=linked_publication(state,evidence,today)
    plan=evidence['plan'] if date.fromisoformat(evidence['plan']['seen_date'])<=today else None
    plan_check='archived_web_table_only'
    if plan and not args.local_archive_dir:
        try:
            with urlopen(plan['source_url'],timeout=12) as response:raw=response.read(5_000_001)
            if len(raw)>5_000_000:raise ValueError('plan page size')
            fetched=parse_plan(raw)
            plan=dict(plan,rows=fetched,raw_sha256=sha256(raw).hexdigest(),seen_date=today.isoformat(),approved=False)
            plan_check='live_source_parsed'
        except (ValueError,OSError) as exc:plan_check='archived_web_table_live_fetch_unavailable'
    rows=[];names={r['issuer']:r.get('name') for r in state['index']}
    def save():args.output.write_text(json.dumps(dict(research_only=True,trading_enabled=False,as_of=today.isoformat(),cb_curve=curve,curve_error=curve_error,public_listed_postings=list(postings.values()),investment_plan=plan,plan_check=plan_check,rows=rows),ensure_ascii=False,indent=2)+'\n')
    for ticker,issuer in GRID.items():
        rs=[(k,r) for k,r in state['progress'].items() if r.get('issuer')==issuer and r.get('months') in ENDINGS and type(r.get('year')) is int and 0<=(today-date(r['year'],r['months'],monthrange(r['year'],r['months'])[1])).days<=210]
        if not rs:rows.append(dict(ticker=ticker,status='no_fresh_filing',approved=False,eligible=False));save();continue
        latest=max((r['year'],r['months']) for _,r in rs)
        candidates=[(k,r) for k,r in rs if (r['year'],r['months'])==latest]
        if len(candidates)!=1:rows.append(dict(ticker=ticker,status='ambiguous_latest',approved=False,eligible=False));save();continue
        key,r=candidates[0]
        row=dict(ticker=ticker,issuer=issuer,key=key,year=r['year'],months=r['months'],currency='RUB',amount_unit='thousand RUB except shares',source=r.get('source'),pdf_sha256=r.get('pdf_sha256'),approved=False,eligible=False,perimeter_verified=False)
        try:
            if r.get('approved') is not False or r.get('eligible') is not False:raise ValueError('unexpected approval')
            if datetime.fromisoformat(r['source']['retrieved_at']).date()>today:raise ValueError('future source retrieval')
            cached=None
            if args.cache:
                args.cache.mkdir(parents=True,exist_ok=True)
                revision=sha256(json.dumps([r['source'],r['pdf_sha256'],r['year'],r['months'],names[issuer],MODEL_SHA,sha256(Path(__file__).read_bytes()).hexdigest()],sort_keys=True).encode()).hexdigest()
                cached=args.cache/(revision+'.json')
            if cached and cached.exists():
                result=json.loads(cached.read_text());row['cached']=True
            else:
                with TemporaryDirectory() as d:
                    raw=(args.local_archive_dir/(r['source']['url'].split('=')[-1]+'.raw')).read_bytes() if args.local_archive_dir else fetch(r['source'],Path(d))
                    result=extract(raw,r,names[issuer],args.data)
                if cached:
                    tmp=cached.with_suffix('.tmp');tmp.write_text(json.dumps(result,ensure_ascii=False));tmp.replace(cached)
            row.update(result);row['observations']=derive(result,ttm.get(issuer))
        except (ValueError,KeyError,OSError,subprocess.SubprocessError) as exc:row.update(status='blocked',reason=str(exc)[:120])
        row['listed_posting']=postings.get(key)
        row['valuation_packet_ready']=False
        row['limitations']=['balance and shares are dated archival observations, not current capital or unrestricted excess cash','lease basis, minority market value, verified unrestricted cash and forecast remain unconfirmed','historical dividends are not future distributions','no independent perimeter/publication review; valuation gates unchanged']
        row['required_valuation_inputs']=fields(ticker);rows.append(row);save();print(ticker,row['status'],list(row.get('fields',{})),row.get('observations',{}),flush=True)
    save();print('CBR 10Y',curve,'grid rows',len(rows))


if __name__=='__main__':main()
