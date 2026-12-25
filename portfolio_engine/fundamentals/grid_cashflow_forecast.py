"""Research-only cash-flow sensitivity with a reconciled tariff revenue baseline.
No market prediction, verified packets, portfolio selection or orders.
"""
import argparse
from collections import defaultdict
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from ..cashflows.ocr_cashflow_review import read_page, read_tsv, run_command, fetch, MODEL_SHA
from ..cashflows.statements import normalized, unpack_pdf
from .manual_filing_report import DEFAULT_EVIDENCE
from .grid_valuation_inputs import GRID, PUBLIC_EVIDENCE, linked_publication, ordered, string, identify

# Page locators discovered from the exact published reports. Numeric values are extracted,
# never supplied by this catalogue. A changed report revision is blocked pending rediscovery.
LOCATORS={'1915122':dict(pl=10,flow=12,revenue=41),'1915188':dict(pl=8,flow=11,revenue=41),
          '1951240':dict(pl=3,flow=5,revenue=17),'1951443':dict(pl=3,flow=6,revenue=18)}
PATS={
 'revenue':r'выручка', 'opex':r'операционные расходы', 'ebit':r'операционная прибыль',
 'transmission':r'передача электроэнергии', 'connections':r'технологическое присоединение к электросетям',
 'other_revenue':r'прочая выручка', 'contracts':r'выручка по договорам с покупателями',
 'lease_rev':r'выручка по договорам аренды', 'discontinued_rev':r'выручка по прекращенной деятельности',
 'da':r'амортизация основных средств,? нематериальных активов и активов в форме права пользования',
 'pre_tax_interest_cash':r'денежные потоки от операционной деятельности до уплаты налога на прибыль и процентов',
 'cash_tax':r'налог на прибыль уплаченный', 'lease_interest':r'проценты уплаченные по договорам аренды',
 'cash_interest':r'проценты уплаченные', 'cfo':r'чистые денежные средства,? полученные от операционной деятельности',
}
KINDS={'pl':{'revenue','opex','ebit'},'revenue':{'transmission','connections','other_revenue','contracts','lease_rev','discontinued_rev'},
       'flow':{'da','pre_tax_interest_cash','cash_tax','lease_interest','cash_interest','cfo'}}
REQUIRED={'revenue','opex','ebit','transmission','contracts','lease_rev','da','cash_tax','lease_interest','cash_interest'}


def clean_label(s):return normalized(s).strip(' |:_.—')


def num(s):
    s=s.strip().replace('{','(').replace('}',')').replace(' ','')
    if s in ('–','—','-'):return 0
    if not re.fullmatch(r'\d{1,15}|\(\d{1,15}\)',s):raise ValueError('ambiguous amount')
    return -int(s[1:-1]) if s.startswith('(') else int(s)


def parse_layout(page,kind,name,year,months):
    """Use native PDF layout only for exact two-column annual tables."""
    if months!=12:return {}
    h=normalized(page[:700]);id_ok=' '+normalized(name)+' ' in ' '+re.sub(r'[^а-яa-z0-9 ]',' ',h)+' '
    if 'тысячах российских рублей' not in h or not ('31 декабря' in h and str(year) in h):return {}
    if kind=='pl' and 'консолидированный отчет о прибыли или убытке' not in h:return {}
    if kind=='flow' and 'консолидированный отчет о движении денежных средств' not in h:return {}
    lines=page.splitlines();start=0
    if kind=='revenue':
        matches=[i for i,l in enumerate(lines) if re.fullmatch(r'(?:примечание\s*)?\d+\.?\s*выручка',normalized(l))]
        if len(matches)!=1:return {}
        start=matches[0]+1;lines=lines[start:start+18]
        hdr=normalized(' '.join(lines[:7]))
        if not re.search(rf'\b{year}\b.{{0,100}}\b{year-1}\b',hdr):return {}
    else:
        lines=lines[:next((i for i,l in enumerate(lines) if 'прочий совокупный доход' in normalized(l)),len(lines))] if kind=='pl' else lines
    # Annual labels sometimes wrap to two lines. Capture exact label and one numeric pair.
    parsed=[]
    for l in lines:
        if not l.strip():continue
        cells=re.split(r'\s{2,}',l.strip());p=None
        if len(cells)>=3:
            try:p=(num(cells[-2]),num(cells[-1]));label=cells[0]
            except ValueError:label=cells[0]
        else:label=cells[0]
        parsed.append((clean_label(label),p))
    return match_rows(parsed,KINDS[kind])


def match_rows(parsed,allowed):
    found=defaultdict(list)
    for i,(l,v) in enumerate(parsed):
        for chunk in ([parsed[i]],parsed[i:i+2] if i+1<len(parsed) else []):
            if not chunk or (len(chunk)>1 and not all(x[0] for x in chunk)):continue
            label=' '.join(x[0] for x in chunk).strip()
            for k in allowed:
                if not re.fullmatch(PATS[k],label):continue
                candidates=[x[1] for x in chunk if x[1] is not None]
                if len(candidates)!=1:found[k].append(None);continue
                found[k].append(candidates[0])
    return {k:v[0] for k,v in found.items() if len(v)==1 and v[0] is not None}


def cell(words):
    # Tesseract cannot be allowed to guess digits, but visually equivalent closing braces are normalized.
    actual=[w for w in words if w['text'] not in ('_','|','__')]
    if not actual or any(w['conf']<55 for w in actual):return None
    try:return num(''.join(w['text'] for w in actual))
    except ValueError:return None


def parse_ocr(tsv,kind,name,year,months):
    w,h,rows=ordered(tsv);top=string(x for r in rows for x in r if x['y']<h*.14)
    id_ok=identify(rows,w,h,name)
    if 'в тысячах российских рублей' not in top:return {},False
    if kind=='pl' and not re.search(r'консолидированный отчет о прибыли (?:или|пли) убытке',top):return {},False
    if kind=='flow' and not re.search(r'консолидированный отчет о движении денежных (?:средств|средетв)',top):return {},False
    if kind=='revenue':
        a=[i for i,r in enumerate(rows) if re.fullmatch(r'(?:примечание\s*)?\d+\.?\s*выручка',string(r))]
        if len(a)!=1:return {},False
        rows=rows[a[0]+1:a[0]+16]
        hdr=rows[:5]
    else:hdr=rows[:12]
    header=string(x for r in hdr for x in r)
    if months==12:
        if '31 декабря' not in header:return {},False
    elif months==9:
        if '30 сентября' not in header or 'девять месяцев' not in header:return {},False
        if kind!='flow' and 'три месяца' not in header:return {},False
    else:return {},False
    expected=[year,year-1] if months==12 or kind=='flow' else [year,year-1,year,year-1]
    years=[(x['x'],int(x['text'])) for r in hdr for x in r if x['text'] in (str(year),str(year-1)) and x['conf']>=65 and x['x']>.4*w]
    years=sorted(years)
    if [v for _,v in years]!=expected:return {},False
    # Numeric columns are centered on the year plus its following 'года'.
    xs=[x+w*.016 for x,_ in years]
    note=[x['x'] for r in hdr for x in r if normalized(x['text']).rstrip('.')=='прим']
    note_x=note[0] if len(note)==1 else None
    if len(xs)==4:
        left=(xs[1]+xs[2])/2;split=(xs[2]+xs[3])/2
        if min(xs[i+1]-xs[i] for i in range(3))<w*.075:return {},False
        label_bound=note_x-w*.01 if note_x is not None else xs[0]-(xs[1]-xs[0])*.45
    else:
        gap=xs[1]-xs[0]
        if gap<w*.10:return {},False
        left=max(xs[0]-gap*.70,note_x+w*.035 if note_x is not None else 0);split=(xs[0]+xs[1])/2
        label_bound=note_x-w*.01 if note_x is not None else left-w*.02
    parsed=[]
    for row in rows:
        # Footnote numbers sit before numeric columns and are not part of row labels.
        # Preserve the conjunction 'и' for textual labels; only isolated high-x note digits removed.
        label_words=[x for x in row if x['x']<label_bound and not (x['x']>.4*w and re.fullmatch(r'\d{1,2},?',x['text']))]
        l=clean_label(string(label_words))
        x=cell([x for x in row if left<=x['x']<split]);y=cell([x for x in row if x['x']>=split]);v=None if x is None or y is None else (x,y)
        if not l and v is None:continue
        parsed.append((l,v))
    return match_rows(parsed,KINDS[kind]),id_ok


def consensus(readings):
    # Native exact layout and OCR are separate extraction paths. Require two
    # agreeing readings, one with an exact issuer title. Any valid disagreement blocks.
    out={};conflicts=[]
    for k in set().union(*(r.keys() for r,_,_ in readings)):
        samples=[(r[k],verified,method) for r,verified,method in readings if k in r]
        if any(s[0]!=samples[0][0] for s in samples):conflicts.append(k);continue
        if len(samples)>=2 and any(s[1] for s in samples):out[k]=dict(value=samples[0][0][0],prior=samples[0][0][1],methods=[x[2] for x in samples])
    return out,conflicts


def historical(raw,rec,hint,name,anchor,data):
    if sha256(raw).hexdigest()!=rec['source']['sha256']:raise ValueError('archive revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=rec['pdf_sha256']:raise ValueError('PDF revision')
    if sha256((data/'rus.traineddata').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('OCR model revision')
    y,m=rec['year'],rec['months'];out={};conflicts=[]
    with TemporaryDirectory() as d:
        root=Path(d);path=root/'report.pdf';path.write_bytes(pdf)
        for kind,page in hint.items():
            readings=[]
            # Native text retrieval of only the relevant page. Non-scan annual pages often have reliable columns.
            if m==12:
                src=run_command(['pdftotext','-layout','-f',str(page),'-l',str(page),str(path),'-'],30).decode()
                r=parse_layout(src,kind,name,y,m)
                if r:
                    exact_name=' '+normalized(name)+' ' in ' '+re.sub(r'[^а-яa-z0-9 ]',' ',normalized(src[:650]))+' '
                    readings.append((r,exact_name,'native_layout'))
                    # Text-based annual statements can be used as an observed source with exact title, date, issuer & arithmetic reconciliation.
                    required=REQUIRED & KINDS[kind]
                    if (exact_name or {'revenue','opex','ebit'}<=out.keys()) and required<=r.keys():
                        out.update({k:dict(value=v[0],prior=v[1],page=page,methods=['native_layout']) for k,v in r.items()});continue
            for dpi in (200,300,250):
                s=read_page(path,data,root,page,dpi)
                r,exact=parse_ocr(s,kind,name,y,m)
                if r:readings.append((r,exact,'ocr_'+str(dpi)))
                a,b=consensus(readings)
                needed=REQUIRED & KINDS[kind]
                if needed<=a.keys():break
            a,b=consensus(readings);conflicts.extend(b)
            out.update({k:dict(v,page=page) for k,v in a.items()})
    # The previously checked CFO and cash CAPEX are immutable source anchors, not forecast inputs.
    if anchor['pdf_sha256']!=rec['pdf_sha256'] or anchor['source']!=rec['source']:raise ValueError('source anchor revision')
    if {'cfo','pre_tax_interest_cash'} & set(conflicts):raise ValueError('cashflow extraction conflict')
    if 'cfo' in out and any(out['cfo'][k]!=anchor['fields']['cfo'][k] for k in ('value','prior')):raise ValueError('CFO anchor disagreement')
    out['cfo_anchor']=dict(anchor['fields']['cfo']);out['capex_anchor']=dict(anchor['fields']['signed_purchases'])
    if {'cash_tax','lease_interest','cash_interest'}<=out.keys():
        pre={k:out['cfo_anchor'][k]-out['cash_tax'][k]-out['lease_interest'][k]-out['cash_interest'][k] for k in ('value','prior')}
        if 'pre_tax_interest_cash' in out and any(out['pre_tax_interest_cash'][k]!=pre[k] for k in pre):raise ValueError('pre-tax cash bridge disagreement')
        if 'pre_tax_interest_cash' not in out:out['pre_tax_interest_cash']=dict(pre,methods=['derived_from_verified_CFO_and_paid_tax_interest'],page=hint['flow'])
    return out,conflicts


def validate(row,annual=False):
    missing=(REQUIRED|{'pre_tax_interest_cash','cfo_anchor','capex_anchor'})-row.keys()
    if missing:return ['missing:'+k for k in sorted(missing)]
    failures=[]
    for col in ('value','prior'):
        v={k:x[col] for k,x in row.items()}
        # Prior annual may include discontinued operations. Keep separate disclosure explicit.
        expected=v['contracts']+v['lease_rev']+v.get('discontinued_rev',0)
        if v['revenue']!=expected:failures.append('revenue_bridge:'+col)
        if not 0<=v['transmission']<=v['revenue'] or v['opex']>=0 or v['da']<0 or v['da']>abs(v['opex']):failures.append('operating_signs:'+col)
        if max(v['cash_tax'],v['cash_interest'],v['lease_interest'],v['capex_anchor'])>0:failures.append('cash_signs:'+col)
        if v['pre_tax_interest_cash']+v['cash_tax']+v['lease_interest']+v['cash_interest']!=v['cfo_anchor'] or ('cfo' in v and v['cfo']!=v['cfo_anchor']):failures.append('cash_reconciliation:'+col)
    return failures


def ttm(annual,current):
    additive={'revenue','transmission','opex','ebit','da','pre_tax_interest_cash','cash_tax','lease_interest','cash_interest','cfo_anchor','capex_anchor'}
    if not additive<=annual.keys() or not additive<=current.keys():raise ValueError('incomplete TTM inputs')
    v={k:annual[k]['value']+current[k]['value']-current[k]['prior'] for k in additive}
    if v['revenue']<=0 or not 0<=v['transmission']<=v['revenue'] or -v['opex']<=v['da'] or v['capex_anchor']>=0 or v['cash_tax']>0:raise ValueError('TTM consistency')
    if v['pre_tax_interest_cash']+v['cash_tax']+v['lease_interest']+v['cash_interest']!=v['cfo_anchor']:raise ValueError('TTM cash reconciliation')
    v.update(other_revenue=v['revenue']-v['transmission'],accrual_opex_ex_da=-v['opex']-v['da'],cash_capex=-v['capex_anchor'],cash_after_tax_before_interest=v['pre_tax_interest_cash']+v['cash_tax'],
        historical_cash_after_capex_before_interest=v['pre_tax_interest_cash']+v['cash_tax']+v['capex_anchor'])
    return v


def sensitivity(v):
    """Prescribed shocks only, not forecasts or probabilities. Cash tax held fixed.
    Assume proportional change in recognized transmission revenue flows to cash;
    cost shock applied to accrual OPEX ex D&A as a proxy; other cash items constant.
    """
    scenarios=[]
    for name,revenue,cost,capex in [('pressure',D('-.05'),D('.05'),D('.10')),('flat_reference',D(0),D(0),D(0)),('tariff_volume_sensitivity',D('.05'),D('.03'),D('.05'))]:
        projected=D(v['transmission'])*(1+revenue)
        cost_proxy=D(v['accrual_opex_ex_da'])*(1+cost)
        capital=D(v['cash_capex'])*(1+capex)
        pre=D(v['pre_tax_interest_cash'])+projected-D(v['transmission'])-(cost_proxy-D(v['accrual_opex_ex_da']))
        result=pre+D(v['cash_tax'])-capital
        scenarios.append(dict(name=name,tariff_volume_revenue_change=str(revenue),cost_shock=str(cost),cash_capex_shock=str(capex),transmission_thousand_rub=str(projected),accrual_opex_ex_da_proxy=str(cost_proxy),cash_capex_thousand_rub=str(capital),cash_before_tax_interest_thousand_rub=str(pre),cash_after_tax_capex_before_interest_proxy=str(result),approved=False,eligible=False))
    return scenarios



def select_pair(state,issuer,cutoff):
    related=[(k,r) for k,r in state['progress'].items() if r.get('issuer')==issuer and type(r.get('year')) is int and r.get('months') in (9,12) and date(r['year'],r['months'],30 if r['months']==9 else 31)<=cutoff]
    interims=[(k,r) for k,r in related if r['months']==9 and (cutoff-date(r['year'],9,30)).days<=210]
    if not interims:raise ValueError('no fresh cumulative interim source')
    year=max(r['year'] for _,r in interims)
    if any(r['months']==12 and r['year']>=year for _,r in related):raise ValueError('newer full-year report requires reviewed source')
    interim=[(k,r) for k,r in interims if r['year']==year]
    annual=[(k,r) for k,r in related if r['months']==12 and r['year']==year-1]
    if len(annual)!=1 or len(interim)!=1:raise ValueError('ambiguous annual/interim sources')
    return annual+interim

def main():
    p=argparse.ArgumentParser()
    for k in ('state','data','output'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cache',type=Path)
    a=p.parse_args();state=json.loads(a.state.read_text());evidence=json.loads(DEFAULT_EVIDENCE.read_text());postings=linked_publication(state,json.loads(PUBLIC_EVIDENCE.read_text()),a.as_of)
    anchors={r['key']:r for r in evidence['rows']};names={r['issuer']:r.get('name') for r in state['index']};rows=[]
    def save():a.output.write_text(json.dumps(dict(research_only=True,trading_enabled=False,as_of=a.as_of.isoformat(),purpose='historical base and conditional cashflow shocks, not verified FCFF or fair value',rows=rows),ensure_ascii=False,indent=2)+'\n')
    for ticker,issuer in GRID.items():
        row=dict(ticker=ticker,issuer=issuer,approved=False,eligible=False,valuation_packet_ready=False,forecast_verified=False)
        try:
            # Match latest fiscal-year and latest cumulative interim records, never stale substitute.
            pair=select_pair(state,issuer,a.as_of)
            source_rows=[]
            for k,r in pair:
                if k not in anchors or k not in postings:raise ValueError('new/unreviewed document needs evidence locators')
                if r.get('approved') is not False or r.get('eligible') is not False:raise ValueError('unexpected archive approval')
                id=r['source']['url'].split('=')[-1];hint=LOCATORS.get(id)
                if not hint:raise ValueError('missing source locator')
                cache=None
                if a.cache:
                    a.cache.mkdir(parents=True,exist_ok=True)
                    digest=sha256(json.dumps([r['source'],r['pdf_sha256'],anchors[k],names[issuer],hint,MODEL_SHA,sha256(Path(__file__).read_bytes()).hexdigest()],sort_keys=True).encode()).hexdigest();cache=a.cache/(digest+'.json')
                if cache and cache.exists():x=json.loads(cache.read_text())
                else:
                    with TemporaryDirectory() as d:
                        raw=(a.local_archive_dir/(id+'.raw')).read_bytes() if a.local_archive_dir else fetch(r['source'],Path(d))
                        obs,conflicts=historical(raw,r,hint,names[issuer],anchors[k],a.data)
                    x=dict(key=k,year=r['year'],months=r['months'],source=r['source'],pdf_sha256=r['pdf_sha256'],listed_posting=postings[k],fields=obs,conflicts=conflicts,blockers=validate(obs,annual=r['months']==12))
                    if cache:cache.write_text(json.dumps(x,ensure_ascii=False))
                source_rows.append(x);print(ticker,id,x['blockers'],x['conflicts'],flush=True)
            row['sources']=source_rows
            if any(x['blockers'] for x in source_rows):raise ValueError('historical_reconciliation_incomplete')
            v=ttm(source_rows[0]['fields'],source_rows[1]['fields']);row['historical_ttm_thousand_rub']=v;row['conditional_scenarios']=sensitivity(v)
            row['status']='conditional_sensitivity_only';row['limitations']=['tariff or volume shocks are assumptions not official tariff forecast','opex excluding D&A is accrual proxy, not verified cash spending','historical cash taxes held constant; lease principal, acquisitions and financing not included','rolling comparability, regional tariff pass-through, capex cash timing and independent review remain unresolved','not a fair value or FCFF forecast']
        except (ValueError,KeyError,OSError,subprocess.SubprocessError) as e:row.update(status='blocked',blocker=str(e)[:160])
        rows.append(row);save()
    print('GRID FORECAST',[(r['ticker'],r['status'],len(r.get('conditional_scenarios',[]))) for r in rows])


if __name__=='__main__':main()
