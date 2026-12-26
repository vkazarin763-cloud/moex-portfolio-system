"""Issuer-reported 2025 tariff-book and regional own-NVV weights.

Not IFRS revenue or profit, not 2027 tariff approval, not a fair value.
Exact annual report archives and named members are pinned and parsed.
"""
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
import argparse
import json
import re
import subprocess
from .fresh_primary_sources import get_raw, page

SOURCES={
 'MRKU': dict(issuer='INN:6671163413',url='https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1934131',
              listing='https://e-disclosure.ru/portal/files.aspx?id=12105&type=2',posted='2026-06-22',
              raw_sha256='0543367b5fd952046f399e737b93c106b66e57b613e5e8e1431c00ddbcc8d638',
              members={'annual':('Годовой отчет Россети Урал/Годовой отчет_Россети Урал_2025.pdf',11533963,'52e00a6d872296353e2c4b6daf89b28b90daae04b704c1ddd495680edf7382d9')}),
 'MRKP': dict(issuer='INN:5260200603',url='https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1933490',
              listing='https://e-disclosure.ru/portal/files.aspx?id=12093&type=2',posted='2026-06-17',
              raw_sha256='862e6a8cf9434479e93ceb15524c780e6062a46c4e3e53467cf40332ea356abd',
              members={'annual':('Годовой отчет Россети Центр и Приволжье за 2025 год с приложениями/Годовой отчет Россети Центр и Приволжье за 2025 год_ИТОГ.pdf',5063227,'b04245713b047862e32905f86bfe2049477f532fe783d64dd086108ad4c4c5b7'),
                       'supplement':('Годовой отчет Россети Центр и Приволжье за 2025 год с приложениями/Приложение 3.  Дополнительная информация к ГО ЦиП 2025.pdf',2165595,'70edff9410267784325a7236c7a72caeaf1978c21b18b59050317997d17fb3c0')}),
}
URALS=('Пермэнерго','Свердловэнерго','Челябэнерго')
CENTRE={
 'Владимирэнерго':'Владимирская область','Ивэнерго':'Ивановская область','Калугаэнерго':'Калужская область',
 'Кировэнерго':'Кировская область','Мариэнерго':'Республика Марий Эл','Нижновэнерго':'Нижегородская область',
 'Рязаньэнерго':'Рязанская область','Тулэнерго':'Тульская область','Удмуртэнерго':'Удмуртская Республика',
}
DEC=re.compile(r'\d{1,3}(?: \d{3})*(?:,\d+)?|\d+(?:,\d+)?')
def n(text):
    text=text.strip()
    if not DEC.fullmatch(text):raise ValueError('invalid numeric table cell')
    return D(text.replace(' ','').replace(',','.'))
def ls(text):
    return [l.strip() for l in text.splitlines() if l.strip()]
def cells(line):
    return re.split(r'\s{2,}',line.strip())
def plain(s):
    return ' '.join(s.lower().replace('ё','е').split())

def members(raw,spec):
    import libarchive
    if len(raw)>30_000_000 or sha256(raw).hexdigest()!=spec['raw_sha256']:raise ValueError('annual archive revision')
    required={v[0]:(k,v[1],v[2]) for k,v in spec['members'].items()}
    output={}
    with libarchive.memory_reader(raw) as ar:
        for i,e in enumerate(ar):
            if i>=40:raise ValueError('too many archive members')
            name=e.pathname.decode('cp866') if isinstance(e.pathname,bytes) else e.pathname
            if name not in required:continue
            k,size,h=required[name]
            if k in output:raise ValueError('duplicate report member')
            if e.size!=size or not 0<size<=20_000_000:raise ValueError('report member size')
            b=b''.join(e.get_blocks())
            if len(b)!=size or sha256(b).hexdigest()!=h or not b.startswith(b'%PDF'):raise ValueError('report PDF revision')
            output[k]=b
    if set(output)!=set(spec['members']):raise ValueError('missing named report member')
    return output

def table_row(text,label,width):
    lines=[]
    for l in ls(text):
        c=cells(l)
        if c[0]==label and len(c)==width+1:
            lines.append([n(x) for x in c[1:]])
    if len(lines)!=1:raise ValueError('ambiguous or missing table row '+label)
    return lines[0]

def ural_block(text):
    """Known long wrapped labels ending in three year values and percentage."""
    lines=ls(text)
    labels={
       'gross':'нвв по передаче электрической',
       'own':'нвв собственная',
       'enes':'услуги пао «фск - россети»',
       'loss':'расходы на покупку потерь',
       'tso':'затраты на услуги тсо',
       'volume':'котловой полезный отпуск',
       'tariff':'средний тариф на услуги по',
    }
    out={};positions={}
    for key,label in labels.items():
        starts=[i for i,l in enumerate(lines) if plain(l).startswith(label)]
        if len(starts)!=1:raise ValueError('Ural label '+key)
        positions[key]=starts[0]
    for key,i in positions.items():
        stop=min([i+4]+[j for j in positions.values() if j>i]);hits=[]
        for l in lines[i:stop]:
            c=cells(l)
            for k,cell in enumerate(c):
                if not cell.endswith('%') or k<3:continue
                try:v=[n(x) for x in c[k-3:k]]
                except ValueError:continue
                hits.append(v)
        if len(hits)!=1:raise ValueError('Ural wrapped columns '+key)
        out[key]=hits[0]
    return out

def validate_branch(row,rounded= D(1)):
    for i in range(3):
        gross=row['gross'][i];own=row['own'][i];vol=row.get('volume',[None]*3)[i];tar=row['tariff'][i]
        if not gross>own>0 or tar<=0:raise ValueError('own NVV / tariff sign')
        if vol is not None:
            if vol<=0 or abs(gross/vol-tar)>D('0.001'):raise ValueError('gross/volume tariff bridge')
        if all(k in row for k in ('enes','loss','tso')) and abs(sum(row[k][i] for k in ('own','enes','loss','tso'))-gross)>rounded:
            raise ValueError('NVV components do not reconcile')

def mrku(pdf):
    txt='\n'.join(page(pdf,n) for n in (54,55,56));lines=ls(txt)
    pos=[]
    for b in URALS:
        hits=[i for i,l in enumerate(lines) if l==b]
        if len(hits)!=1:raise ValueError('Ural branch identity')
        pos.append(hits[0])
    if pos!=sorted(pos):raise ValueError('Ural region order')
    result=[]
    for j,b in enumerate(URALS):
        text='\n'.join(lines[pos[j]+1:pos[j+1] if j+1<len(pos) else len(lines)])
        # Last branch shares page 56 with subsequent tariff summary.
        if j==2:
            text=text.split('Стандартизированные тарифные')[0]
        row=ural_block(text);validate_branch(row)
        result.append(dict(branch=b,**row))
    agg=ural_block(page(pdf,58))
    validate_branch(agg)
    # The official full report prints 123745, branch sums reconcile exactly
    # within each rounded amount. Do not mix with online graphic rounding.
    for k in ('gross','own','enes','loss','tso','volume'):
        if any(abs(sum(b[k][i] for b in result)-agg[k][i])>D(2) for i in range(3)):
            raise ValueError('Ural aggregate discrepancy '+k)
    return result,agg

def mrkp(annual,supplement):
    t=page(supplement,28);next_page=page(supplement,29)
    if 'Динамика НВВ филиалов Россети Центр и Приволжье в 2023-2025' not in t or 'Собственная**' not in t or 'млн руб.' not in t:
        raise ValueError('Centre tariff supplement context')
    # NBB table first page, tariff table crosses into page 29.
    tables=t.split('Средневзвешенные тарифы на услуги по передаче')
    if len(tables)!=2:raise ValueError('Centre tariff table boundary')
    gross_table,tariff_head=tables;tariffs=tariff_head+'\n'+next_page.split('Методика расчета')[0]
    rows=[]
    for b,reg in CENTRE.items():
        v=table_row(gross_table,b,6);tar=table_row(tariffs,reg,3)
        row=dict(branch=b,region=reg,gross=v[::2],own=v[1::2],tariff=tar)
        validate_branch(row);rows.append(row)
    v=table_row(gross_table,'Итого',6);tar=table_row(tariffs,'Итого',3)
    agg=dict(gross=v[::2],own=v[1::2],tariff=tar)
    for k in ('gross','own'):
        if any(abs(sum(r[k][i] for r in rows)-agg[k][i])>D('.3') for i in range(3)):
            raise ValueError('Centre aggregate discrepancy '+k)
    # Independently corroborate the published 2025 own & total tariff book
    # in the main report (same archive, distinct named PDF).
    p102=page(annual,102);p103=page(annual,103)
    def row3(text,label,skip=0):
        hits=[]
        lines=ls(text)
        for i,l in enumerate(lines):
            if not plain(l).startswith(label):continue
            c=cells(lines[i+skip]);nums=[]
            for x in c:
                try:nums.append(n(x.lstrip('+')))
                except ValueError:pass
            if len(nums)>=3:hits.append(nums[:3])
        if len(hits)!=1:raise ValueError('Centre main row '+label)
        return hits[0]
    # The wrapped rows have numeric columns on the same row or next row.
    main_gross=row3(p102,'нвв по передаче электрической энергии',1)
    main_own=row3(p102,'нвв собственная60')
    if main_gross!=agg['gross'] or main_own!=agg['own']:raise ValueError('Centre main/supplement conflict')
    agg['enes']=row3(p102,'услуги пао «россети»')
    agg['loss']=row3(p102,'расходы на покупку потерь электрической',1)
    agg['tso']=row3(p102,'затраты на услуги тсо (в соответствии с',1)
    agg['volume']=row3(p103,'котловой полезный отпуск',1)
    # 2023–24 catch different contractual model; 2025 model "котел сверху"
    # everywhere, hence only that year's gross/volume is compared.
    if abs(sum(agg[k][2] for k in ('own','enes','loss','tso'))-agg['gross'][2])>D('.3'):
        raise ValueError('Centre 2025 components do not reconcile')
    if abs(agg['gross'][2]/agg['volume'][2]-agg['tariff'][2])>D('.001'):
        raise ValueError('Centre 2025 tariff bridge')
    return rows,agg

def fmt(v):
    return str(v.quantize(D('0.001')))
def physical_volume(ticker,pdf,rows,agg):
    if ticker=='MRKU':
        t=page(pdf,47)
        for r in rows:
            v=table_row(t,r['branch'],4)
            r['physical_actual_2025']=v[1]
        total=table_row(t,'ПАО «Россети Урал»',4)[1]
        if sum(r['physical_actual_2025'] for r in rows)!=total:
            raise ValueError('Ural physical volume reconciliation')
    else:
        hits=re.findall(r'(\d{1,3} \d{3},\d) млн кВт • ч – полезный отпуск',page(pdf,55))
        if len(hits)!=1:raise ValueError('Centre physical volume')
        total=n(hits[0])
    if total<=0:raise ValueError('physical volume sign')
    return total

def report_company(ticker,rows,agg,physical=None):
    out=[]
    total=agg['gross'][2];own=agg['own'][2]
    for r in rows:
        a={k:fmt(v[2]) for k,v in r.items() if isinstance(v,list)}
        a.update(branch=r['branch'],region=r.get('region',r['branch']),
                 own_nvv_weight_pct=fmt(r['own'][2]*100/own),gross_nvv_weight_pct=fmt(r['gross'][2]*100/total),
                 own_nvv_plus_one_pct_million_rub=fmt(r['own'][2]/100))
        if 'physical_actual_2025' in r:
            a['physical_actual_volume_million_kwh']=fmt(r['physical_actual_2025'])
        if ticker=='MRKP':
            v=r['gross'][2];rate=r['tariff'][2]
            # Do NOT describe this as measured branch volumes: rounded
            # published gross NVV divided by rounded rate gives an interval.
            a.update(implied_regulated_volume_million_kwh=fmt(v/rate),
                     rounding_lower=fmt((v-D('.05'))/(rate+D('.0005'))),
                     rounding_upper=fmt((v+D('.05'))/(rate-D('.0005'))))
        out.append(a)
    if ticker=='MRKP':
        lo=sum((r['gross'][2]-D('.05'))/(r['tariff'][2]+D('.0005')) for r in rows)
        hi=sum((r['gross'][2]+D('.05'))/(r['tariff'][2]-D('.0005')) for r in rows)
        if not lo<=agg['volume'][2]<=hi:raise ValueError('Centre 2025 implied branch volumes vs aggregate')
    else:lo=hi=agg['volume'][2]
    max_b=max(rows,key=lambda x:x['own'][2])
    return dict(ticker=ticker,issuer=SOURCES[ticker]['issuer'],scope='2025 regulated tariff book, parent company branches, not consolidated IFRS revenue',
                branches=out,aggregate={k:[fmt(x) for x in v] for k,v in agg.items()},
                own_share_of_gross_pct=fmt(100*own/total),
                own_nvv_yoy_pct=fmt(100*(own/agg['own'][1]-1)),
                gross_nvv_yoy_pct=fmt(100*(total/agg['gross'][1]-1)),
                pass_through_cost_book_million_rub=fmt(total-own),
                volume_rounding_interval_million_kwh=[fmt(lo),fmt(hi)],
                own_nvv_plus_one_pct_million_rub=fmt(own/100),
                largest_own_nvv_branch=max_b['branch'],
                largest_own_nvv_plus_five_pct_million_rub=fmt(max_b['own'][2]*D('.05')),
                physical_actual_volume_million_kwh=fmt(physical) if physical is not None else None,
                physical_minus_regulated_volume_million_kwh=fmt(physical-agg['volume'][2]) if physical is not None else None,
                verified_corporate_ifrs_forecast=False,verified_2027_tariff=False,
                limitations=['historical approved tariff book reported by issuer, not current 2027 regional orders',
                             'own NVV is a regulated building block, not net profit; gross includes ENES, network losses and other grid operators',
                             'do not substitute physical actual delivered energy for approved regulatory volume',
                             'do not infer consolidated IFRS revenue, price or trade from a single regional tariff']+
                             (['MRKP regional volume is implied from rounded rates and NVV, not independently measured','2023-24 gross book used mixed settlement models, unlike 2025'] if ticker=='MRKP' else []))

def build(cutoff,local=None,cache=None):
    if cutoff<date(2026,12,26):raise ValueError('review cutoff')
    if cache:cache.mkdir(parents=True,exist_ok=True)
    out=[]
    for t,s in SOURCES.items():
        try:
            raw=(local/(t+'-ar.raw')).read_bytes() if local else get_raw(s,None,cache)
            docs=members(raw,s)
            rows,agg=mrku(docs['annual']) if t=='MRKU' else mrkp(docs['annual'],docs['supplement'])
            physical=physical_volume(t,docs['annual'],rows,agg)
            out.append(dict(status='historical_regulatory_components_only',source=s,**report_company(t,rows,agg,physical)))
        except (ValueError,OSError,ArithmeticError,KeyError,RuntimeError,subprocess.SubprocessError) as e:
            out.append(dict(ticker=t,issuer=s['issuer'],status='blocked',source=s,blocker=str(e),verified_corporate_ifrs_forecast=False,verified_2027_tariff=False))
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),rows=out,
                summary=dict(companies=len(out),verified_historical_regulatory_books=sum(r['status']=='historical_regulatory_components_only' for r in out),
                             verified_2027_tariff_books=0,approved_valuations=0))

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--local-dir',type=Path);p.add_argument('--cache',type=Path);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();r=build(a.as_of,a.local_dir,a.cache)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')
    print('REGIONAL GRID TARIFF HISTORY',r['summary'],[(x['ticker'],x['status'],x.get('blocker')) for x in r['rows']])
if __name__=='__main__':main()
