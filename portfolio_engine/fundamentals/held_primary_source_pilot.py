"""Re-read PHOR cash flow and newly located UWGN interim primary PDF, paper research only."""
import argparse
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from ..cashflows.ocr_cashflow_review import fetch
from ..cashflows.statements import unpack_pdf
from .grid_cashflow_forecast import select_pair

UWGN='https://www.uniwagon.com/media/documents/NPK_OVK_IFRS_Cons_FS_6m_2026_v3.pdf'
UWGN_HASH='3f099f13e8d6127b661870581cf1e03efb5a11dd644761751745da7cc3c99943'
VTB='https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1912826'
VTB_RAW='f1e1af6234a52d06dafa8976430a6577ba848e2249cddacf3009beb02fcbada7'
VTB_PDF='18a4b6203badaa69dcfcd7a1ee056387194c86efd9f2eb264a8c7b29208c095d'
PHOR={'1925210':('707dde5ecc48cd5aa6c0e06c8c9ced40b165ceacfb67bfe800b27d5f0f662325','c5600649416af90606706c73d62b4f2741a68e42dbf7216f2b6ee501bfaa09e6',10),
      '1948230':('bc3e906b574edc289d5a40e1913a0001a783c6fd9e094900def65ebc22e4aaf3','a1fcc0a6eb361889625ee06785c3044a75db243d4e383d9264e89746dd7a1c1b',7)}

def page(pdf,n):
    r=subprocess.run(['pdftotext','-layout','-f',str(n),'-l',str(n),'-','-'],input=pdf,capture_output=True,check=True,timeout=12)
    return r.stdout.decode('utf8').replace('\xa0',' ')
def integer(s):
    if s in ('-','—'):return 0
    if not re.fullmatch(r'(?:\(\d{1,3}(?:[ ,]\d{3})*\)|\d{1,3}(?:[ ,]\d{3})*)',s):raise ValueError('bad number: '+s)
    return int(s.replace(',','').replace(' ','').replace('(','-').replace(')',''))
def row(p,label):
    matches=[]
    for line in p.splitlines():
        c=re.split(r'\s{2,}',line.strip())
        if len(c)>1 and c[0]==label:
            vals=c[1:]
            if len(vals)==3 and re.fullmatch(r'\d{1,2}',vals[0]):vals=vals[1:]
            if len(vals)!=2:raise ValueError('unexpected row width')
            matches.append(list(map(integer,vals)))
    if len(matches)!=1:raise ValueError('row missing or ambiguous: '+label)
    return matches[0]
def read_phor(raw,r,fid):
    h,pdfh,n=PHOR[fid]
    if sha256(raw).hexdigest()!=h or r['source']['sha256']!=h:raise ValueError('archive hash')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=pdfh or r['pdf_sha256']!=pdfh:raise ValueError('pdf hash')
    head=page(pdf,1);p=page(pdf,n)
    if 'ФосАгро' not in head or 'Млн руб.' not in p:raise ValueError('issuer/unit')
    if 'от операционной деятельности' not in p or 'инвестиционной деятельности' not in p:raise ValueError('cash flow page')
    d={k:row(p,l) for k,l in {
       'cfo':'Денежные средства от операционной деятельности',
       'purchases':'Приобретение основных средств и нематериальных активов',
       'capitalized_interest':'Капитализированные проценты уплаченные',
       'rou_advances':'права пользования' if fid=='1925210' else 'пользования',
       'income_tax':'Налог на прибыль уплаченный',
       'interest_paid':'Финансовые расходы уплаченные',
       'pre_tax_interest_cfo':'уплаты налога на прибыль и процентов' if fid=='1925210' else 'налога на прибыль и процентов'
       }.items()}
    for i in range(2):
        if d['pre_tax_interest_cfo'][i]+d['income_tax'][i]+d['interest_paid'][i]!=d['cfo'][i]:raise ValueError('CFO bridge')
        if any(d[k][i]>0 for k in ('purchases','capitalized_interest','rou_advances')):raise ValueError('investment sign')
    for k,m,sign in [('cfo','cfo',1),('purchases','cash_capex',-1)]:
        o=r['observations'][m]
        if (o['value'],o['scale'],o['currency'])!=(sign*d[k][0],6,'RUB'):raise ValueError('archive metric conflict')
    if r['months']==9:
        if r['observations']['cfo']['prior']!=d['cfo'][1] or r['observations']['combined']['prior']!=d['purchases'][1]:raise ValueError('comparative conflict')
    return d
def phor_ttm(a,b):
    v={k:a[k][0]+b[k][0]-b[k][1] for k in a}
    v['after_purchases']=v['cfo']+v['purchases']
    v['after_capitalized_interest_and_rou_advances']=v['after_purchases']+v['capitalized_interest']+v['rou_advances']
    return v
def read_uwgn(pdf):
    if sha256(pdf).hexdigest()!=UWGN_HASH:raise ValueError('UWGN source revision')
    title=page(pdf,1)
    if not ('Вагонная Компания' in title and '30 июня 2026 года' in title):raise ValueError('UWGN identity/date')
    a=page(pdf,4);b=page(pdf,5)
    if 'ОСНОВАНИЕ ДЛЯ ВЫВОДА С ОГОВОРКОЙ' not in a or 'ВЫВОД С ОГОВОРКОЙ' not in b:raise ValueError('review qualifier missing')
    pl,bal,cash,inv=(page(pdf,n) for n in (6,7,9,10))
    if any('в миллионах российских рублей' not in p for p in (pl,bal,cash,inv)):raise ValueError('UWGN units')
    fields={k:row(pl,l) for k,l in {'revenue':'Выручка','cost_of_sales':'Себестоимость','gross_profit':'Валовая прибыль','operating_profit':'Операционная прибыль','profit':'Прибыль за период'}.items()}
    fields.update({k:row(bal,l) for k,l in {'assets':'ИТОГО АКТИВЫ','equity':'Итого собственный капитал и резервы','liabilities':'ИТОГО ОБЯЗАТЕЛЬСТВА'}.items()})
    fields.update({k:row(cash,l) for k,l in {'cfo':'деятельности','fleet_expansion_in_cfo':'парка железнодорожных вагонов'}.items()})
    fields['ppe_investment']=row(inv,'авансовые платежи');fields['intangibles_investment']=row(inv,'Приобретение нематериальных активов')
    for i in range(2):
        if fields['revenue'][i]+fields['cost_of_sales'][i]!=fields['gross_profit'][i] or fields['equity'][i]+fields['liabilities'][i]!=fields['assets'][i]:raise ValueError('UWGN statements bridge')
        if any(fields[k][i]>0 for k in ('fleet_expansion_in_cfo','ppe_investment','intangibles_investment')):raise ValueError('investment sign')
    fields['cfo_less_investing_purchases']=[fields['cfo'][i]+fields['ppe_investment'][i]+fields['intangibles_investment'][i] for i in range(2)]
    fields['cfo_before_fleet_expansion_proxy']=[fields['cfo'][i]-fields['fleet_expansion_in_cfo'][i] for i in range(2)]
    return fields

def read_vtb(raw):
    if sha256(raw).hexdigest()!=VTB_RAW:raise ValueError('VTB archive revision')
    pdf=unpack_pdf(raw)
    if sha256(pdf).hexdigest()!=VTB_PDF:raise ValueError('VTB PDF revision')
    title=page(pdf,1);p=page(pdf,5);eq=page(pdf,8)
    if not ('Банк ВТБ' in title and '31 ДЕКАБРЯ 2025 ГОДА' in title and 'В МИЛЛИАРДАХ РОССИЙСКИХ РУБЛЕЙ' in p and 'В МИЛЛИАРДАХ РОССИЙСКИХ РУБЛЕЙ' in eq):raise ValueError('VTB identity or units')
    def decimal(s):
        if not re.fullmatch(r'(?:\(\d{1,3}(?: \d{3})*,\d\)|\d{1,3}(?: \d{3})*,\d)',s):raise ValueError('VTB decimal')
        return D(s.replace(' ','').replace(',','.').replace('(','-').replace(')',''))
    def vals(p,label,n,change=False):
        found=[]
        for l in p.splitlines():
            c=re.split(r'\s{2,}',l.strip())
            if c[0]==label and len(c)>1:
                a=c[1:]
                if change:
                    if not a[-1].endswith('%'):raise ValueError('VTB change column')
                    a=a[:-1]
                    if len(a)==n+1 and a[0].isdigit():a=a[1:]
                if len(a)!=n:raise ValueError('VTB row width')
                found.append(list(map(decimal,a)))
        if len(found)!=1:raise ValueError('VTB row ambiguity: '+label)
        return found[0]
    v={k:vals(p,l,2,True) for k,l in {'group_profit':'Чистая прибыль','parent_profit':'Акционеров материнского банка','minority_profit':'Неконтрольные доли участия','nii':'Чистые процентные доходы','net_fee_income':'Чистые комиссионные доходы'}.items()}
    equity=vals(eq,'На 31 декабря 2025 г.',9)
    if equity[6]+equity[7]!=equity[8] or abs(sum(equity[:6])-equity[6])>D('.1'):raise ValueError('VTB equity bridge')
    for i in range(2):
        if v['parent_profit'][i]+v['minority_profit'][i]!=v['group_profit'][i]:raise ValueError('VTB earnings bridge')
    v['parent_equity_end_2025']=equity[6];v['total_equity_end_2025']=equity[8]
    return v

def report(state,cutoff,local,cache):
    out=dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),rows=[])
    if cache:cache.mkdir(parents=True,exist_ok=True)
    for ticker,issuer in [('PHOR','INN:7736216869'),('UWGN','INN:7705522866'),('VTBR','INN:7702070139')]:
        rowout=dict(ticker=ticker,issuer=issuer,approved=False,eligible=False,valuation_packet_ready=False,status='blocked',units='million RUB')
        try:
            if ticker=='PHOR':
                pair=select_pair(state,issuer,cutoff);vals=[];sources=[]
                for key,r in pair:
                    fid=r['source']['url'].split('=')[-1]
                    if fid not in PHOR or r.get('approved') is not False or r.get('eligible') is not False or r.get('ticker')!=ticker:raise ValueError('new/unreviewed filing')
                    if date.fromisoformat(r['source']['retrieved_at'][:10])>cutoff:raise ValueError('future source')
                    with TemporaryDirectory() as d:
                        raw=(local/(fid+'.raw')).read_bytes() if local else fetch(r['source'],cache or Path(d))
                    v=read_phor(raw,r,fid);vals.append(v);sources.append(dict(key=key,source=r['source'],pdf_sha256=r['pdf_sha256'],fields=v))
                rowout.update(status='primary_cash_bridge_only',sources=sources,historical_ttm=phor_ttm(*vals),
                              limitations=['CFO less purchase rows differs from cash including capitalized interest and ROU advances','not FCFF or fair value'])
            elif ticker=='UWGN':
                if not date(2026,12,25)<=cutoff or (cutoff-date(2026,6,30)).days>210:raise ValueError('source review date or age')
                if any(r.get('issuer')==issuer and (r['year'],r['months'])>(2026,6) for r in state['progress'].values()):raise ValueError('newer archive filing needs review')
                target=cache/(UWGN_HASH+'.pdf') if cache else None
                if local:pdf=(local/'uwgn-2026.pdf').read_bytes()
                elif target and target.exists():pdf=target.read_bytes()
                else:
                    with urlopen(UWGN,timeout=25) as r:
                        if r.geturl()!=UWGN:raise ValueError('redirect')
                        pdf=r.read(15_000_001)
                    if len(pdf)>15_000_000:raise ValueError('oversized')
                vals=read_uwgn(pdf)
                if target and not target.exists():target.write_bytes(pdf)
                rowout.update(status='primary_interim_recovered_qualified_review',period_end='2026-06-30',source_url=UWGN,pdf_sha256=UWGN_HASH,
                              fields=vals,review_qualified=True,limitations=['qualified review: ultimate control and completeness of related-party disclosures','fleet expansion included in reported CFO; do not subtract twice','annual special-purpose report not reconciled; no TTM or valuation'])
            else:
                if cutoff<date(2026,12,25):raise ValueError('source review date')
                with TemporaryDirectory() as d:
                    raw=(local/'vtb-2025.raw').read_bytes() if local else fetch({'url':VTB,'sha256':VTB_RAW},cache or Path(d))
                vals=read_vtb(raw)
                rowout.update(status='primary_annual_recovered_stale',period_end='2025-12-31',source_url=VTB,pdf_sha256=VTB_PDF,
                              units='billion RUB',fields=vals,limitations=['old annual; latest consolidated 9M2026 identified but download unavailable','parent capital includes perpetual instruments and 2026 share changes not reconciled','no current valuation'])
        except (ValueError,KeyError,OSError,ArithmeticError,subprocess.SubprocessError) as e:rowout['blocker']=str(e)[:160]
        out['rows'].append(rowout)
    return out
def main():
    p=argparse.ArgumentParser()
    for k in ('state','output'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True)
    p.add_argument('--local-archive-dir',type=Path);p.add_argument('--cache',type=Path)
    a=p.parse_args();r=report(json.loads(a.state.read_text()),a.as_of,a.local_archive_dir,a.cache)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,default=str)+'\n')
    print('HELD PRIMARY SOURCES',[(x['ticker'],x['status'],x.get('blocker')) for x in r['rows']],flush=True)
if __name__=='__main__':main()
