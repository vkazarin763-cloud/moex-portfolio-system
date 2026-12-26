"""Public expectations revisions as of 26 Dec 2026; no order or weight writes.

An annual survey is a leading macro input, NOT an event-specific consensus,
a probability of a rate move, or a stock-price return. Map it to the current
paper portfolio's evidence gaps and conditional debt sensitivities.
"""
import argparse
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
from .held_thesis_audit import guard, number
from .held_fundamental_coverage import ROUTE_BY_KEY

SURVEY='https://www.cbr.ru/content/document/file/193892/survey_pdf.pdf'
SURVEY_HASH='96ed0c532dcba0604e752c00981c1ab447aeb6f271a279a5ab8d7eaeb75d00ca'
KEY='https://www.cbr.ru/press/PR?file=18122026_133000key.htm'
OBSERVED=date(2026,12,26)
# Explicit scopes: annual means unless inflation Dec/Dec and GDP year/year.
FIELDS=[
 ('inflation_dec_dec_pct','ИПЦ','(%, дек. к дек. пред. года)',D('5.2'),D('5.0'),'percentage_points'),
 ('inflation_annual_mean_pct','ИПЦ','(% к пред. году, в среднем',D('6.1'),D('5.8'),'percentage_points'),
 ('policy_rate_annual_mean_pct','Ключевая ставка','(в % годовых, в среднем за год',D('13.5'),D('12.8'),'percentage_points'),
 ('real_gdp_growth_pct','ВВП','(%, г/г)',D('1.1'),D('1.2'),'percentage_points'),
 ('nominal_wage_growth_pct','Номинальная заработная','(%, г/г, в среднем за год)',D('7.6'),D('7.5'),'percentage_points'),
 ('usd_rub_annual_mean','Курс USD/RUB','(руб. за долл., в среднем',D('88.0'),D('89.4'),'RUB_per_USD'),
 ('oil_tax_annual_mean_usd','Цена нефти для','(долл. США за баррель,',D('60'),D('59'),'USD_per_barrel'),
]
ROUTES={
 'regulated_grid':['policy_rate_annual_mean_pct','inflation_annual_mean_pct'],
 'power_generation_or_integrated':['policy_rate_annual_mean_pct','inflation_annual_mean_pct','real_gdp_growth_pct'],
 'oil_gas':['oil_tax_annual_mean_usd','usd_rub_annual_mean','policy_rate_annual_mean_pct'],
 'mining_metals_chemicals':['usd_rub_annual_mean','oil_tax_annual_mean_usd','policy_rate_annual_mean_pct','inflation_annual_mean_pct'],
 'agriculture':['inflation_annual_mean_pct','nominal_wage_growth_pct','policy_rate_annual_mean_pct','usd_rub_annual_mean'],
 'transport':['real_gdp_growth_pct','oil_tax_annual_mean_usd','usd_rub_annual_mean','policy_rate_annual_mean_pct'],
 'industrial':['real_gdp_growth_pct','policy_rate_annual_mean_pct','nominal_wage_growth_pct'],
 'consumer':['inflation_annual_mean_pct','nominal_wage_growth_pct','real_gdp_growth_pct','policy_rate_annual_mean_pct'],
 'technology':['policy_rate_annual_mean_pct','nominal_wage_growth_pct','real_gdp_growth_pct'],
 'healthcare':['nominal_wage_growth_pct','inflation_annual_mean_pct','policy_rate_annual_mean_pct'],
 'bank_or_bank_group':['policy_rate_annual_mean_pct','inflation_dec_dec_pct','real_gdp_growth_pct'],
 'financial_or_holding':['policy_rate_annual_mean_pct','real_gdp_growth_pct','usd_rub_annual_mean'],
}
FINANCIAL={'bank_or_bank_group','financial_or_holding'}
UNITS={'RUB million':D(1),'RUB million; pct fields are percentages':D(1),
       'RUB x 10^6':D(1),'RUB x 10^3':D('.001'),'thousand RUB':D('.001'),
       'million RUB':D(1),'RUB x 10^9':D(1000),'billion RUB':D(1000)}

def fmt(v):return str(v.quantize(D('.001')))
def sha(raw):return sha256(raw).hexdigest()

def extract_survey(raw):
    if sha(raw)!=SURVEY_HASH:raise ValueError('survey PDF revision')
    r=subprocess.run(['pdftotext','-layout','-f','1','-l','2','-','-'],input=raw,capture_output=True,check=True,timeout=20)
    text=r.stdout.decode('utf-8').replace('\xa0',' ')
    first=text.split('\f')[0]
    if ('09.12.2026' not in first or 'Результаты опроса: декабрь 2026 года' not in first or
        'В скобках - результаты опроса в октябре 2026 года' not in first or '2027' not in first):
        raise ValueError('survey date/revision context')
    lines=first.splitlines();result={}
    for metric,label,scope,current,previous,unit in FIELDS:
        candidates=[]
        for i,line in enumerate(lines):
            if line.strip().startswith(label):
                block=lines[i:i+5]
                if scope not in '\n'.join(block):continue
                right=[x[76:] for x in block]
                a=[];b=[]
                for x in right:
                    x=x.strip()
                    if re.fullmatch(r'-?\d+(?:,\d+)?(?:\s+-?\d+(?:,\d+)?){3}',x):
                        a=[D(v.replace(',','.')) for v in x.split()]
                    elif re.fullmatch(r'\(-?\d+(?:,\d+)?\)(?:\s*\(-?\d+(?:,\d+)?\)){3}',x):
                        b=[D(v.replace(',','.')) for v in re.findall(r'\((-?\d+(?:,\d+)?)\)',x)]
                if len(a)==len(b)==4:candidates.append((a[1],b[1]))
        if len(candidates)!=1 or candidates[0]!=(current,previous):raise ValueError('reviewed survey row mismatch '+metric)
        result[metric]=dict(current_december=fmt(current),previous_october=fmt(previous),change=fmt(current-previous),change_unit=unit,reference_year=2027)
    return dict(published='2026-12-09',survey_window='2026-12-04/2026-12-08',source=SURVEY,source_sha256=SURVEY_HASH,
                reference='median forecasts of economists, not event-specific consensus',metrics=result)

class Text(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.buf=[];self.skip=0
    def handle_starttag(self,t,attrs):
        if t in ('style','script'):self.skip+=1
    def handle_endtag(self,t):
        if t in ('style','script') and self.skip:self.skip-=1
    def handle_data(self,d):
        if not self.skip:self.buf.append(d)

def extract_calendar(raw):
    p=Text();p.feed(raw.decode('utf-8'));t=' '.join(' '.join(p.buf).split()).lower()
    for phrase in ('18 декабря 2026','14,00% годовых','30 декабря 2026 года','12 февраля 2027 года','13:30 по московскому времени'):
        if phrase not in t:raise ValueError('CBR event source missing '+phrase)
    return dict(source=KEY,source_sha256=sha(raw),published='2026-12-18',last_policy_rate_pct='14.00',events=[
        dict(event='CBR discussion summary',status='confirmed_on_public_schedule',day='2026-12-30',time_moscow=None),
        dict(event='CBR key rate decision',status='confirmed_on_public_schedule',day='2027-02-12',time_moscow='13:30'),
        dict(event='YDEX FY2026 results',status='estimated_watch_window_not_confirmed',window='2027-02-08/2027-02-20',source='https://ir.yandex.ru/events')])

def magnitude(x):
    v=x[0] if isinstance(x,list) and len(x)==2 else x
    n=number(v)
    if n<0:raise ValueError('negative gross borrowing')
    return n

def debt_exposure(row,rate_increase):
    # Gross borrowing only, never assume deposits, leases, net debt, or bank
    # liabilities all reprice. Do not mix statement modules or currencies.
    if row['route_candidate'] in FINANCIAL:return dict(status='financial_sector_specific_balance_sheet_required')
    if not row['effective_period_current']:return dict(status='missing_current_period')
    candidates={}
    for e in row['evidence']:
        if e['period']!=row['effective_period'] or e['kind'] not in ('primary_historical','grid_balance','limited_scope_historical','qualified_historical'):continue
        f=e['fields'];factor=UNITS.get(e['unit'])
        if factor is None:continue
        for keys in (('long_debt','short_debt'),('borrow_long','borrow_short')):
            if not all(k in f and f[k] is not None for k in keys):continue
            val=sum(magnitude(f[k]) for k in keys)*factor
            candidates.setdefault(val,[]).append(dict(module=e['module'],unit=e['unit'],keys=keys,sources=e['source_refs'],kind=e['kind']))
    if len(candidates)!=1:return dict(status='no_unique_current_gross_borrowing_anchor',candidate_count=len(candidates))
    amount,refs=next(iter(candidates.items()))
    return dict(status='conditional_sensitivity_only',gross_reported_borrowings_rub_million=fmt(amount),source_refs=refs,
                repricing_assumptions=[dict(repriced_share_pct=str(p),additional_annual_pre_tax_interest_rub_million=fmt(amount*rate_increase*D(p)/10000)) for p in (25,50,100)],
                limitation='all else equal; no maturities, floating/fixed split, hedging, or specific spread established; not projected company expense')

def build(ledger,lh,review_day,survey,calendar):
    guard(ledger)
    if not OBSERVED<=review_day<date(2027,1,1) or not 0<=(review_day-date.fromisoformat(ledger['as_of'])).days<=7:raise ValueError('initial vintage chronology')
    rows=ledger['rows'];total=sum(number(r['gross_mark_rub']) for r in rows)
    if len(rows)!=ledger['summary']['issuers'] or len({r['issuer'] for r in rows})!=len(rows) or total!=number(ledger['summary']['gross_mark_rub']) or total<=0:raise ValueError('ledger population/gross')
    rate=number(survey['metrics']['policy_rate_annual_mean_pct']['change'])
    out=[]
    for r in rows:
        route=r['route_candidate']
        if any(r.get(k) is not False for k in ('approved','eligible','valuation_packet_ready')):raise ValueError('approval')
        if route is not None and any(ROUTE_BY_KEY.get((t,r['issuer']))!=route for t in r['tickers']):raise ValueError('issuer route')
        out.append(dict(issuer=r['issuer'],tickers=r['tickers'],sector_candidate=route,
           relevant_public_macro_revisions=ROUTES.get(route,[]),gross_weight_pct=fmt(100*number(r['gross_mark_rub'])/total),
           borrowing_sensitivity=debt_exposure(r,rate),event_consensus_verified=False,event_specific_surprise=None,
           status='context_only_no_verified_event_consensus_or_forward_expected_return',
           proposed_weight_change_bp=0,execution_allowed=False,approved=False,eligible=False))
    return dict(research_only=True,trading_enabled=False,as_of=review_day.isoformat(),evidence_as_of=ledger['as_of'],paper_observed_at=ledger['paper_observed_at'],
                ledger_sha256=lh,survey=survey,calendar=calendar,rows=out,summary=dict(issuers=len(out),routed=sum(bool(r['relevant_public_macro_revisions']) for r in out),
                gross_borrowing_sensitivity_issuers=sum(r['borrowing_sensitivity']['status']=='conditional_sensitivity_only' for r in out),event_specific_consensus_verified=0,proposed_weight_changes=0),
                sensitivity_per_1bn_rub_repriced_annual_million=fmt(D(1000)*rate/100),limitations=['macro revision is annual forecast input, not market-implied event surprise or stock return',
                 'relevance channels are not company calibrated exposure; oil for tax is not Brent; no unsupported FX sign or pricing',
                 'no actual trades, no simulated allocation on missing consensus and return evidence'])
def main():
    p=argparse.ArgumentParser()
    for k in ('ledger','survey','calendar','output'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True)
    a=p.parse_args();raw=a.ledger.read_bytes()
    r=build(json.loads(raw),sha(raw),a.as_of,extract_survey(a.survey.read_bytes()),extract_calendar(a.calendar.read_bytes()))
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print('ANTICIPATORY MACRO CONTEXT',r['summary'],'per billion sensitivity',r['sensitivity_per_1bn_rub_repriced_annual_million'])
if __name__=='__main__':main()
