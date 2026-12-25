"""Research-only Sber IFRS history: preserve ordinary/preferred/perpetual distinctions."""
import argparse
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from ..cashflows.ocr_cashflow_review import fetch
from ..cashflows.statements import unpack_pdf
from .grid_cashflow_forecast import select_pair

ISSUER='INN:7707083893'
SOURCES={
 '1912839':('2026-02-26','031ae7772c01f50c2ae763f89dbe910c610efe2bca1620875e1ecd722839a012','06ac4bd4164d576e8256c1458730b04e505a5a784868fb93a81041e92e00f91f'),
 '1948483':('2026-10-28','4e88bc8426759834883520fb265c64f8b099940c6ba69b234039f3a14ce5ae66','bfb59dab3fe2cea96c2c4a6a91395f8f9686e4b91c7bea70e809b4e43be0fc2f')
}
RELEASES={
 '1912839':'https://www.sberbank.com/ru/investor-relations/groupresults/ifrs_february26_reporting_for_the_4th_quarter',
 '1948483':'https://www.sberbank.com/ru/investor-relations/groupresults/msfo/msfo_2026_results_of_work_q3'
}

def amount(s):
    if s=='—':return D(0)
    if not re.fullmatch(r'(?:\(\d{1,3}(?: \d{3})*(?:,\d+)?\)|\d{1,3}(?: \d{3})*(?:,\d+)?)',s):
        raise ValueError('invalid numeric cell')
    return D(s.replace(' ','').replace(',','.').replace('(','-').replace(')',''))

def cells(page,label,n):
    found=[]
    for line in page.splitlines():
        p=re.split(r'\s{2,}',line.strip())
        if len(p)>1 and p[0]==label:
            vals=p[1:]
            if len(vals)==n+1 and re.fullmatch(r'\d{1,2}',vals[0]):vals=vals[1:]
            if len(vals)!=n:raise ValueError('unexpected columns: '+label)
            found.append([amount(v) for v in vals])
    if len(found)!=1:raise ValueError('missing or duplicate: '+label)
    return found[0]

def close(a,b,tol=D('.1')):
    if abs(a-b)>tol:raise ValueError('accounting reconciliation failed')

def balance(p):
    labels={'assets':'ИТОГО АКТИВОВ','liabilities':'ИТОГО ОБЯЗАТЕЛЬСТВ',
            'owners_equity':'акционерам Банка','noncontrolling_equity':'Неконтрольная доля участия',
            'total_equity':'ИТОГО СОБСТВЕННЫХ СРЕДСТВ','perpetual':'Бессрочный субординированный займ'}
    r={k:cells(p,v,2) for k,v in labels.items()}
    for i in range(2):
        close(r['assets'][i],r['liabilities'][i]+r['total_equity'][i])
        close(r['total_equity'][i],r['owners_equity'][i]+r['noncontrolling_equity'][i])
        if not 0<r['perpetual'][i]<r['owners_equity'][i]:raise ValueError('perpetual basis')
    return r

def earnings(pl,note,annual):
    n=2 if annual else 4
    period='год' if annual else 'период'
    r={'group_profit':cells(pl,'Прибыль за '+period,n),'owners_profit':cells(pl,'- акционеров Банка',n),
       'minority_profit':cells(pl,'- неконтрольную долю участия',n),
       'preferred_deduction':cells(note,'привилегированным акциям',n),
       'ordinary_profit':cells(note,'владеющих обыкновенными акциями',n),
       'weighted_average_ordinary_shares_billion':cells(note,'в обращении (в миллиардах штук)',n),
       'basic_diluted_eps_rub':cells(note,'на акцию)',n)}
    owner_check=cells(note,'Прибыль за '+period+', принадлежащая акционерам Банка',n)
    r['perpetual_coupon_deduction']=cells(note,'субординированному займу',n) if annual else [D(0)]*n
    if not annual and 'субординированному займу' in note:raise ValueError('unexpected interim coupon basis')
    for i in range(n):
        close(r['group_profit'][i],r['owners_profit'][i]+r['minority_profit'][i])
        close(r['owners_profit'][i],owner_check[i])
        close(r['ordinary_profit'][i],r['owners_profit'][i]+r['preferred_deduction'][i]+r['perpetual_coupon_deduction'][i])
        close(r['basic_diluted_eps_rub'][i],cells(pl,'приходящаяся на акционеров Банка',n)[i],D('.01'))
        if not r['weighted_average_ordinary_shares_billion'][i]>0:raise ValueError('invalid shares')
    return r

def extract(raw,record,fileid):
    posted,archive_hash,pdf_hash=SOURCES[fileid]
    if sha256(raw).hexdigest()!=archive_hash or record['source']['sha256']!=archive_hash:raise ValueError('archive hash')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=pdf_hash or record['pdf_sha256']!=pdf_hash:raise ValueError('pdf hash')
    annual=record['months']==12
    if (annual,fileid) not in [(True,'1912839'),(False,'1948483')]:raise ValueError('source period')
    def page(i):
        out=subprocess.run(['pdftotext','-layout','-f',str(i),'-l',str(i),'-','-'],input=pdf,capture_output=True,timeout=12,check=True)
        return out.stdout.decode('utf8').replace('\xa0',' ')
    title=page(1)
    if 'Сбербанк России' not in title:raise ValueError('issuer')
    bal=page(5);pl=page(6);note=page(89 if annual else 48)
    if not ('в миллиардах российских рублей' in bal and 'консолидированный отчет о финансовом положении' in bal):raise ValueError('units or balance page')
    if not ('Прибыль на акцию и дивиденды' in note and ('За год, закончившийся 31 декабря' if annual else 'За девять месяцев,') in note):raise ValueError('EPS page or period')
    if ('за 2025 год' if annual else '30 сентября 2026 года') not in title:raise ValueError('document date')
    r=dict(balance=balance(bal),earnings=earnings(pl,note,annual),pages=[1,5,6,89 if annual else 48])
    if not annual:
        equity=page(8)
        prior=cells(equity,'Остаток на 30 сентября 2025 года (неаудированные данные)',9)
        current=cells(equity,'Остаток на 30 сентября 2026 года (неаудированные данные)',9)
        close(current[6],r['balance']['owners_equity'][0]);close(current[2],r['balance']['perpetual'][0])
        close(current[8],r['balance']['total_equity'][0])
        close(prior[6]+prior[7],prior[8])
        r['prior_interim_owner_equity']=prior[6];r['prior_interim_perpetual']=prior[2]
        # Dividend entitlement vs actual cash is distinct; exclude treasury shares.
        flat=' '.join(note.split())
        announced=re.findall(r'дивиденды за (202[45]) год в размере (\d+,\d+) миллиарда рублей \(включая (\d+,\d+) миллиарда рублей по обыкновенным акциям и (\d+,\d+) миллиарда рублей по привилегированным акциям',flat)
        paid=re.findall(r'Сумма уплаченных дивидендов за девять месяцев (202[56]) года составила (\d+,\d+) миллиарда рублей по обыкновенным акциям и (\d+,\d+) миллиарда рублей по привилегированным акциям',flat)
        if [x[0] for x in announced]!=['2025','2024'] or [x[0] for x in paid]!=['2026','2025']:raise ValueError('dividend disclosure')
        r['dividends_declared']=[dict(profit_year=int(y),gross=amount(g),treasury_ordinary=amount(o),treasury_preferred=amount(p),external=amount(g)-amount(o)-amount(p)) for y,g,o,p in announced]
        r['dividends_cash_paid_9m']=[dict(payment_year=int(y),ordinary=amount(o),preferred=amount(p)) for y,o,p in paid]
        lines=[l for l in equity.splitlines() if l.strip().startswith('Дивиденды объявленные')]
        if len(lines)!=2:raise ValueError('equity dividend row')
        for d,l in zip(reversed(r['dividends_declared']),lines):
            v=cells(l,'Дивиденды объявленные',9)
            close(-v[6],d['external'])
        cap=page(75)
        r['basel_group_capital']=cells(cap,'Общий капитал',2)
        r['basel_group_rwa']=cells(cap,'Активы, взвешенные с учетом риска',2)
        r['basel_group_ratio_pct']=cells(cap,'(Общий капитал / Активы, взвешенные с учетом риска), %',2)
        for i in range(2):close(r['basel_group_capital'][i]/r['basel_group_rwa'][i]*100,r['basel_group_ratio_pct'][i])
        r['pages'] += [8,75]
    return r

def derive(annual,interim):
    a=annual['balance'];b=interim['balance']
    for k in a:close(a[k][0],b[k][1])
    ae=annual['earnings'];be=interim['earnings']
    ttm={k:ae[k][0]+be[k][0]-be[k][1] for k in ('group_profit','owners_profit','ordinary_profit','preferred_deduction','perpetual_coupon_deduction')}
    equity=b['owners_equity'][0]-b['perpetual'][0]
    prior=interim['prior_interim_owner_equity']-interim['prior_interim_perpetual']
    if min(equity,prior)<=0:raise ValueError('equity basis')
    ttm['all_share_classes_equity_ex_perpetual']=equity
    ttm['prior_all_share_classes_equity_ex_perpetual']=prior
    ttm['historical_all_share_classes_roe_two_point_pct']=(ttm['owners_profit']+ttm['perpetual_coupon_deduction'])/((equity+prior)/2)*100
    close(ttm['ordinary_profit'],ttm['owners_profit']+ttm['preferred_deduction']+ttm['perpetual_coupon_deduction'])
    return ttm

def report(state,cutoff,local=None,cache=None):
    out=dict(research_only=True,trading_enabled=False,ticker='SBER',issuer=ISSUER,as_of=cutoff.isoformat(),
             approved=False,eligible=False,valuation_packet_ready=False,forecast_verified=False,
             status='blocked',units='RUB billion except EPS and ratios',sources=[])
    try:
        pair=select_pair(state,ISSUER,cutoff); results=[]
        for key,r in pair:
            fid=r['source']['url'].split('=')[-1]
            if fid not in SOURCES or r.get('ticker')!='SBER' or r.get('approved') is not False or r.get('eligible') is not False:raise ValueError('new or unreviewed filing')
            posted,raw_hash,pdf_hash=SOURCES[fid]
            if not date(r['year'],r['months'],30 if r['months']==9 else 31)<=date.fromisoformat(posted)<=date.fromisoformat(r['source']['retrieved_at'][:10])<=cutoff:raise ValueError('date')
            if r['source']['sha256']!=raw_hash or r['pdf_sha256']!=pdf_hash:raise ValueError('changed source')
            # Cache raw archival bytes, not computed facts; recheck every hash and identity.
            if cache:cache.mkdir(parents=True,exist_ok=True)
            with TemporaryDirectory() as d:
                raw=(local/(fid+'.raw')).read_bytes() if local else fetch(r['source'],cache or Path(d))
            result=extract(raw,r,fid);results.append(result)
            out['sources'].append(dict(key=key,published=posted,source=r['source'],pdf_sha256=pdf_hash,official_release=RELEASES[fid],reported=result))
        out['historical_ttm']=derive(*results)
        out['status']='historical_inputs_only'
        out['limitations']=['all-share book is not ordinary-share book; preferred rights and current class-specific outstanding shares unresolved','weighted-average shares rounded and not period-end fully diluted count','two-point historical ROE is not normalized forecast ROE','Basel total capital ratio differs from regulatory N20.0; payout capacity requires future RWA and capital planning','no price target, verified payout or investment decision']
    except (ValueError,KeyError,OSError,ArithmeticError,subprocess.SubprocessError) as e:
        out['blocker']=str(e)[:160]
    return out

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--state',type=Path,required=True);p.add_argument('--as-of',type=date.fromisoformat,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cache',type=Path)
    a=p.parse_args();r=report(json.loads(a.state.read_text()),a.as_of,a.local_archive_dir,a.cache)
    a.output.write_text(json.dumps(r,default=str,ensure_ascii=False,indent=2)+'\n')
    print('BANK INPUTS',r['status'],len(r['sources']),r.get('blocker',''),r.get('historical_ttm',''),flush=True)

if __name__=='__main__':main()
