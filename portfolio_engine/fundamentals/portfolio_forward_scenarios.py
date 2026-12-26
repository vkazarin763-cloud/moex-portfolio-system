"""Three-year, explicit hypothetical scenarios over the five largest paper issuers.

Historical TTM is a run-rate anchor, NOT calendar 2026 or sustainable earnings.
No forecast confidence, fair value, investment recommendation or trading output.
"""
from datetime import date
from decimal import Decimal as D, ROUND_HALF_UP
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import re
import subprocess

from .fresh_primary_sources import get_raw, page
from ..cashflows.statements import unpack_pdf
from ..cashflows.ocr_cashflow_review import MODEL_SHA

VERSION = "1"
UNITS = "RUB million"
REVIEW_DAY = date(2026,12,26)
SCOPE = "consolidated reported annual financial statements; RUB million"
CASES = ("downside","base","upside")
# These are explicit sensitivities, not issuer forecasts, extrapolated consensus,
# calibrated probabilities or estimates of regional tariffs.
PROFILES = {
    # nominal effective transmission revenue per unit, volume, other revenue
    # (changes each year). No claim that final regional decisions match these.
    'grid': {
        'downside': dict(tariff=[6,4,3],volume=[-2,-1,-1],other=[2,2,2],profit_pp=-3,cfo_pp=-4,capex_pp=2),
        'base': dict(tariff=[10,7,5],volume=[0,0,0],other=[5,4,4],profit_pp=0,cfo_pp=0,capex_pp=0),
        'upside': dict(tariff=[14,10,8],volume=[2,2,1],other=[7,6,5],profit_pp=2,cfo_pp=2,capex_pp=-1),
    },
    'PHOR': {
        'downside':dict(growth=[-8,-3,0],profit_pp=-4,cfo_pp=-3,capex_pp=2),
        'base':dict(growth=[2,4,4],profit_pp=0,cfo_pp=0,capex_pp=0),
        'upside':dict(growth=[10,8,6],profit_pp=3,cfo_pp=4,capex_pp=-1),
    },
    'GCHE':{
        'downside':dict(growth=[-2,0,2],profit_pp=-3,cfo_pp=-3,capex_pp=2),
        'base':dict(growth=[5,6,6],profit_pp=0,cfo_pp=0,capex_pp=0),
        'upside':dict(growth=[9,8,7],profit_pp=2,cfo_pp=2,capex_pp=-1),
    },
    'YDEX':{
        'downside':dict(growth=[7,6,5],profit_pp=-3,cfo_pp=-4,capex_pp=3),
        'base':dict(growth=[15,12,10],profit_pp=0,cfo_pp=0,capex_pp=0),
        'upside':dict(growth=[22,18,15],profit_pp=2,cfo_pp=2,capex_pp=-1),
    },
}
IDENTITIES = {"MRKU":"INN:6671163413","MRKP":"INN:5260200603","PHOR":"INN:7736216869",
              "GCHE":"INN:7718560636","YDEX":"INN:3900019850"}
MODULES = {"MRKU":("grid_cash","thousand RUB"),"MRKP":("grid_cash","thousand RUB"),
           "PHOR":("primary","million RUB"),"GCHE":("cash","RUB million; pct fields are percentages"),
           "YDEX":("fresh","RUB x 10^6")}
CONTEXT = {
    "macro": {"url":"https://cbr.ru/content/document/file/198897/forecast_261023.pdf",
              "date":"2026-10-23","note":"Bank of Russia October medium-term projection: 2027 mean annual inflation 5.2–5.7%, 2028–29 4%; nominal scenario sensitivities here are not central bank issuer forecasts."},
    "MRKU":{"url":"https://report2025.rosseti-ural.ru/investiczionnaya-deyatelnost/",
            "note":"Issuer 2025 annual report long-term investment plan covers 2026–29; financing with VAT is not consolidated cash purchases and is not substituted."},
    "MRKP":{"url":"https://e-disclosure.ru/portal/files.aspx?id=12093&type=4",
            "note":"Regional tariff orders, actual tariff mix, network losses and regulatory investment plan cash timing are not independently reconciled."},
    "PHOR":{"url":"https://www.phosagro.ru/press/company/phosagro-board-of-directors-calls-extraordinary-meeting-of-shareholders-for-2-december/",
            "date":"2026-10-30","note":"Commodity/FX, input cost and capitalized interest sensitivities; auditor qualification and high investment burden remain. Declared payouts from prior retained earnings are not projected recurring cash."},
    "GCHE":{"note":"Volume/feed cost, meat prices, debt and cash interest risks: explicit sensitivities, no verified multi-year issuer guidance."},
    "YDEX":{"url":"https://ir.yandex.ru/press-releases?id=10-12-2026-01&year=2026",
            "date":"2026-12-10","note":"Issuer reinstated 2026 adjusted EBITDA guidance (~350bn RUB); that differs from IFRS profit and is not extrapolated. Auto.ru removal, AI infrastructure and dilution remain unresolved."},
}
# Exact report revisions, manually reviewed owner/net profit numbers. Verify
# each row on the exact PDF page. Two independent 200/300 dpi reads for
# scanned MRKP; native layout for MRKU and PHOR. All figures in printed units.
# Values include all printed columns; use annual and cumulative 9m columns.
SPECS = {
 'MRKP':[
    dict(id='MRKP-FY',fid='1915122',period='2025-12-31',page=10,ocr=True,scale=3,
         raw='3ccd3c6a68b4fd7584ea823d0b4e715003fd17897a1c9df751d8301dfaf8f5a2',pdf='211be01bfc6770aa1028e9e9cb469721387ae50e1cd94f4218b8a92492944166',
         group=[23558501,16433157],owner=[23558501,16433157],minority=None),
    dict(id='MRKP-Q',fid='1951240',period='2026-09-30',page=3,ocr=True,scale=3,
         raw='b130438d8ec5fb53e0f4aaa945ed40fec9a8124296da31a0d01a0af29cfb54dc',pdf='c552a102a0e8c376b75f1d07f73e36432264684b8d689148607ef93b5771778d',
         group=[6414252,4901824,21252897,16887593],owner=[6414252,4901824,21252897,16887593],minority=None),
 ],
 'MRKU':[
    dict(id='MRKU-FY',fid='1915188',period='2025-12-31',page=8,ocr=False,scale=3,
         raw='56c7b58e6e4004ba7c292ed7f785574a1a63afb608f3e4eda758e823045641e5',pdf='2369da46d17952c201da73f74f46b24f1bfbc8d08e6bd2b2e63912714d138078',
         group=[13298079,12650708],owner=[13167097,12409388],minority=[130982,241320]),
    dict(id='MRKU-Q',fid='1951443',period='2026-09-30',page=3,ocr=False,scale=3,
         raw='74747d7a5ca7218fd35aeaf4aaea1398c46b34e2d813b9efe7408ece93bf8732',pdf='d077df91bc3e8a56ee8bd7075c0ae49f0a33b688553b7275dcf948242c47ebe6',
         group=[1895272,3875751,13403978,9126690],owner=[1849876,3846740,13234150,9021532],minority=[45396,29011,169828,105158]),
 ],
 'PHOR':[
    dict(id='PHOR-FY',fid='1925210',period='2025-12-31',page=8,ocr=False,scale=6,
         raw='707dde5ecc48cd5aa6c0e06c8c9ced40b165ceacfb67bfe800b27d5f0f662325',pdf='c5600649416af90606706c73d62b4f2741a68e42dbf7216f2b6ee501bfaa09e6',
         group=[114243,84469],owner=[114205,84430],minority=[38,39],revenue=[573628,507689]),
    dict(id='PHOR-Q',fid='1948230',period='2026-09-30',page=5,ocr=False,scale=6,
         raw='bc3e906b574edc289d5a40e1913a0001a783c6fd9e094900def65ebc22e4aaf3',pdf='a1fcc0a6eb361889625ee06785c3044a75db243d4e383d9264e89746dd7a1c1b',
         group=[31302,95692,12649,20150],owner=[31294,95671,12644,20141],minority=[8,21,5,9],revenue=[446061,441736,164673,143180]),
 ]}
URL="https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid="
HEX=re.compile(r'[a-f0-9]{64}')

def number(x):
    if isinstance(x,bool):raise ValueError("boolean value")
    v=D(str(x))
    if not v.is_finite():raise ValueError("nonfinite number")
    return v

def compact(t):
    return re.sub(r'[^а-яa-z0-9]','',t.casefold().replace('ё','е'))

def assert_reviewed_line(text,labels,values,note=""):
    # Exact pinned revision with explicit expected value sequence, not a
    # generic OCR amount parser. Reject all unexpected digit strings/signs.
    hits=[l for l in text.splitlines() if any(compact(l).startswith(label) for label in labels)]
    if not hits:raise ValueError("missing reviewed PDF row "+labels[0])
    line=hits[0]
    if '(' in line or ')' in line:raise ValueError("unexpected sign in positive row")
    actual=''.join(re.findall(r'[0-9]',line))
    expected=note+''.join(str(v) for v in values)
    if actual!=expected:raise ValueError("reviewed row digit mismatch "+labels[0])

def verify_profit_page(ticker,s,text):
    if s['scale']==3:
        if 'тысячахроссийскихрублей' not in compact(text[:900]):raise ValueError('grid currency units')
        assert_reviewed_line(text,('прибыльзапериод','прибыльзаперstод'),s['group'])
        assert_reviewed_line(text,('собственникамкомпании',),s['owner'])
        if s['minority'] is not None:assert_reviewed_line(text,('держателямнеконтролирующихдолей',),s['minority'])
    else:
        if 'млнруб' not in compact(text[:900]):raise ValueError('PHOR currency units')
        assert_reviewed_line(text,('прибыльзаотчетныйгод','прибыльзаотчетныйпериод'),s['group'])
        assert_reviewed_line(text,('акционерамкомпании',),s['owner'])
        assert_reviewed_line(text,('держателямнеконтролирующихдолей',),s['minority'])
        assert_reviewed_line(text,('выручка',),s['revenue'],'5')
    if s['minority'] is None:
        if s['group']!=s['owner']:raise ValueError('owner and group not identical')
    elif any(g!=o+m for g,o,m in zip(s['group'],s['owner'],s['minority'])):raise ValueError('profit attribution')

def extract_profit(ticker,s,raw,data):
    if sha256(raw).hexdigest()!=s['raw']:raise ValueError('profit source raw revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=s['pdf']:raise ValueError('profit PDF revision')
    if s['ocr']:
        if not data or sha256((data/'rus.traineddata').read_bytes()).hexdigest()!=MODEL_SHA:raise ValueError('OCR model revision')
        with TemporaryDirectory() as td:
            p=Path(td)/'report.pdf';p.write_bytes(pdf)
            for dpi in (200,300):
                dest=Path(td)/str(dpi)
                subprocess.run(['pdftoppm','-f',str(s['page']),'-l',str(s['page']),'-r',str(dpi),'-png','-singlefile',str(p),str(dest)],check=True,timeout=30,capture_output=True)
                text=subprocess.run(['tesseract',str(dest)+'.png','stdout','--tessdata-dir',str(data),'-l','rus','--psm','6'],check=True,capture_output=True,timeout=45).stdout.decode()
                verify_profit_page(ticker,s,text)
    else:verify_profit_page(ticker,s,page(pdf,s['page']))
    return s['owner']

def roll_reviewed(ticker,refs,local,data,cache):
    docs=SPECS[ticker]
    refset={(r['period'],r['url'],r['raw_sha256'],r['pdf_sha256']) for r in refs}
    if refset!={(s['period'],URL+s['fid'],s['raw'],s['pdf']) for s in docs}:raise ValueError('profit sources no longer match current ledger')
    values={}
    for s in docs:
        spec=dict(url=URL+s['fid'],raw_sha256=s['raw'])
        raw=(local/(s['id']+'.raw')).read_bytes() if local else get_raw(spec,None,cache)
        extract_profit(ticker,s,raw,data)
    a,b=docs
    scale=D(10)**(a['scale']-6)
    if a['scale']!=b['scale']:raise ValueError('cross-scale bridge')
    # Grid interim reports print 3m columns first; PHOR prints 9m first.
    i=0 if ticker=='PHOR' else 2
    for field in ('owner','revenue'):
        if field in a and field in b:values[field]=(D(a[field][0])+D(b[field][i])-D(b[field][i+1]))*scale
    return values, [dict(ticker=ticker,period=s['period'],page=s['page'],raw_sha256=s['raw'],pdf_sha256=s['pdf'],method='two_render_ocr' if s['ocr'] else 'native_exact_layout',url=URL+s['fid']) for s in docs]

def historical(row,local,data,cache):
    ticker=row['tickers'][0]
    if row['issuer']!=IDENTITIES[ticker] or row.get('primary_numeric') is not True or row.get('ttm_present') is not True or row.get('effective_period_current') is not True:raise ValueError('issuer or primary evidence mismatch')
    mod,unit=MODULES[ticker]
    matches=[e for e in row['evidence'] if e['module']==mod and e['unit']==unit and e.get('period')==row['effective_period']]
    if len(matches)!=1:raise ValueError('historical anchor missing/ambiguous')
    e=matches[0];refs=e['source_refs']
    if not HEX.fullmatch(e['artifact_sha256']) or len(refs)!=2 or {x['period'] for x in refs}!={'2025-12-31',row['effective_period']} or any(not HEX.fullmatch(x['raw_sha256']) or not HEX.fullmatch(x['pdf_sha256']) for x in refs):raise ValueError('historical source lineage')
    v={k:number(x) for k,x in e['historical_ttm'].items()}
    extra=[];review= row.get('current_reporting_scope',{}).get('assessment') or {}
    if ticker in SPECS:
        extra_values,extra=roll_reviewed(ticker,refs,local,data,cache)
        owner=extra_values['owner']
    else:owner=v['owner_profit']
    if mod=='grid_cash':
        rev=v['revenue']/1000;cfo=v['cfo_anchor']/1000;cap=v['cash_capex']/1000;trans=v['transmission']/1000
        if not 0<trans<=rev:raise ValueError('transmission revenue')
        if v['capex_anchor']!=-v['cash_capex']:raise ValueError('grid capex sign mismatch')
    elif ticker=='PHOR':
        rev=extra_values['revenue'];cfo=v['cfo'];cap=-v['purchases'];trans=None
    else:
        rev=v['revenue'];cfo=v['cfo'];cap=-v['cash_purchases' if ticker=='GCHE' else 'purchases'];trans=None
    if rev<=0 or cap<0:raise ValueError('cash anchor sign')
    return dict(revenue=rev,owner_profit=owner,cfo=cfo,cash_purchases=cap,transmission=trans,
                scope_review=review.get('review','not_established'),scope_basis=review.get('basis','not_established'),
                source_refs=refs,owner_profit_review=extra,source_artifact_sha256=e['artifact_sha256'],
                extra_phor_investments=-(v['capitalized_interest']+v['rou_advances']) if ticker=='PHOR' else None)

def q(v):
    return str(v.quantize(D('0.001'),rounding=ROUND_HALF_UP))

def project(anchor,profile):
    revenue=anchor['revenue']; tr=anchor['transmission']; other=revenue-tr if tr is not None else None
    pm=anchor['owner_profit']/revenue+number(profile['profit_pp'])/100
    cm=anchor['cfo']/revenue+number(profile['cfo_pp'])/100
    capm=anchor['cash_purchases']/revenue+number(profile['capex_pp'])/100
    if capm<0 or abs(pm)>1 or abs(cm)>1 or capm>1:raise ValueError('scenario margins outside model range')
    outputs=[]
    for i,year in enumerate((2027,2028,2029)):
        if tr is not None:
            tr*= (1+number(profile['tariff'][i])/100)*(1+number(profile['volume'][i])/100)
            other*=1+number(profile['other'][i])/100
            revenue=tr+other
        else: revenue*=1+number(profile['growth'][i])/100
        out=dict(revenue=revenue,owner_profit=revenue*pm,cfo=revenue*cm,cash_purchases=revenue*capm)
        out['cfo_less_cash_purchases']=out['cfo']-out['cash_purchases']
        if anchor['extra_phor_investments'] is not None:
            out['cfo_less_cash_purchases_and_separate_investment_rows']=out['cfo_less_cash_purchases']-revenue*anchor['extra_phor_investments']/anchor['revenue']
        outputs.append(dict(year=year,metrics={k:q(v) for k,v in out.items()}))
    return outputs

def build(raw,cutoff,local=None,data=None,cache=None):
    if not REVIEW_DAY<=cutoff<date(2027,1,1):raise ValueError('scenario vintage; new review required outside initial 2026 window')
    ledger=json.loads(raw); digest=sha256(raw).hexdigest()
    if ledger['research_only'] is not True or ledger['trading_enabled'] is not False:raise ValueError('non-research ledger')
    observed=date.fromisoformat(ledger['paper_observed_at'][:10])
    if not observed<=date.fromisoformat(ledger['as_of'])<=cutoff or (cutoff-observed).days>7:raise ValueError('stale or future portfolio snapshot')
    rows=ledger['rows']
    if len({r['issuer'] for r in rows})!=len(rows):raise ValueError('duplicate issuer')
    if any(number(r['gross_mark_rub'])<=0 for r in rows):raise ValueError('invalid gross')
    gross=sum(number(r['gross_mark_rub']) for r in rows)
    if gross!=number(ledger['summary']['gross_mark_rub']):raise ValueError('gross coverage mismatch')
    top=sorted(rows,key=lambda r:(-number(r['gross_mark_rub']),r['issuer']))[:5]
    records=[];result=[]
    if cache:cache.mkdir(parents=True,exist_ok=True)
    for r in top:
        tick=r['tickers'][0];base=dict(ticker=tick,issuer=r['issuer'],gross_mark_rub=r['gross_mark_rub'],status='blocked',verified_fair_value_rub=None,approved=False,eligible=False)
        try:
            if len(r['tickers'])!=1 or tick not in IDENTITIES:raise ValueError('no reviewed scenario profile for top issuer')
            anchor=historical(r,local,data,cache)
            profiles=PROFILES['grid' if tick in ('MRKU','MRKP') else tick]
            anchor_public={k:q(v) if isinstance(v,D) else v for k,v in anchor.items()}
            scenarios={case:project(anchor,profiles[case]) for case in CASES}
            # Verify direction ordering for cash residual and profit; no
            # scenario rank across companies, and no probabilities.
            for i in range(3):
                for metric in ('revenue','owner_profit','cfo','cfo_less_cash_purchases'):
                    numbers=[number(scenarios[case][i]['metrics'][metric]) for case in CASES]
                    if numbers!=sorted(numbers):raise ValueError('scenario order '+metric)
            base.update(status='explicit_hypothesis_not_forecast',anchor_period=r['effective_period'],
                        anchor=anchor_public,assumptions=profiles,scenarios=scenarios,context=CONTEXT[tick])
            for case,years in scenarios.items():
                for year in years:
                    y=year['year']
                    for metric,v in year['metrics'].items():
                        records.append(dict(issuer=r['issuer'],ticker=tick,metric=metric,unit=UNITS,scope=SCOPE,
                            period_start=f'{y}-01-01',period_end=f'{y}-12-31',case=case,
                            forecast_as_of=cutoff.isoformat(),source_observed_at=cutoff.isoformat(),
                            method_id='portfolio_forward_scenarios',method_version=VERSION,predicted=v,
                            source_artifact_sha256=digest,status='explicit_hypothesis_not_forecast'))
        except (ValueError,TypeError,KeyError,OSError,ArithmeticError,subprocess.SubprocessError) as err:base['blocker']=str(err)[:160]
        result.append(base)
    exposure=sum(number(r['gross_mark_rub']) for r in result)
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),paper_observed_at=ledger['paper_observed_at'],
                source_artifact_sha256=digest,rows=result,forecast_records=records,context=CONTEXT['macro'],
                summary=dict(selected_issuers=len(top),scenario_issuers=sum(r['status']=='explicit_hypothesis_not_forecast' for r in result),
                    top_gross_pct=q(100*exposure/gross),forecast_records=len(records),verified_fair_values=0),
                limitations=['historical trailing 12 months is a run-rate anchor, not calendar 2026 actual; 2027 starts from that anchor without Q4 extrapolation',
                    'all assumptions are illustrative, uncalibrated scenario inputs; not issuer management forecasts or probability estimates',
                    'reported CFO minus cash purchases is not FCFF, cash available for distribution, or expected stock return',
                    'no valuation on qualified or limited scopes; TTM comparisons may involve changes in accounting scope',
                    'taxes, financing, normalized working capital, regional tariffs/volume and capex plan not independently forecast; no trades or portfolio change'])

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--ledger',type=Path,required=True);p.add_argument('--as-of',type=date.fromisoformat,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--local-dir',type=Path)
    p.add_argument('--data',type=Path);p.add_argument('--cache',type=Path)
    a=p.parse_args();r=build(a.ledger.read_bytes(),a.as_of,a.local_dir,a.data,a.cache)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')
    print('PORTFOLIO FORWARD SCENARIOS',r['summary'],[(x['ticker'],x['status'],x.get('blocker')) for x in r['rows']])

if __name__=='__main__':main()
