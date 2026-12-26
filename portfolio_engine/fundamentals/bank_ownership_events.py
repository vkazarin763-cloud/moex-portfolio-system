"""Exact-source bank ownership and post-report event research; never supplies orders or fair value."""
from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import argparse
import json
import re
import subprocess
import zipfile

MBNK='INN:7702045051'
T='INN:2540283195'
MAX_BYTES=12_000_000
SOURCES={
    'mbnk_fy': dict(url='https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1913471',
        raw_sha256='59db7e033c1c46cfa2e309a122caa63786bb7a62df4842ab88e71ffb2e8e75ac',
        pdf_sha256='04adbe93ae7d03d9c22fdb28195bcd798484d5cfc03bebe4888605385c228d9c',
        published='2026-03-04', period='2025-12-31', pages=[67,68], format='zip'),
    'mbnk_9m': dict(url='https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1950795',
        raw_sha256='e472aa6c8ef3423364f00c60afbeb9fb37bb7a53657a5f76bac664a600101d00',
        pdf_sha256='32ac65f8a90f791e37d73370344576623ca845a494f30c43dbcb049f55c1cee6',
        published='2026-11-19', period='2026-09-30', pages=[5,6,44,45,46,64,65], format='zip'),
    't_tochka': dict(url='https://cdn.tbank-online.com/static/documents/1069a667-82e9-49ec-a289-0b0523d434bf.pdf',
        raw_sha256='ab92a83f81ab06fc9ea6ffebad3783a12b13d4bf392db06ae539c412b850da1a',
        pdf_sha256='ab92a83f81ab06fc9ea6ffebad3783a12b13d4bf392db06ae539c412b850da1a',
        published='2026-12-21', period='2026-12-21', pages=[1],format='pdf')
}
# Native-text markers at specific verified pages, not generic document-wide matching.
MARKERS={
    'mbnk_fy': {67: ['397 590','201 562'], 68:['14 431','3 124','11 304','35 902 901','31 декабря 2025']},
    'mbnk_9m': {44:['37 526 637','600 привилегированных','500 руб.'], 45:['1 950','10 млн','2 009','1 424'],
        46:['12 140','9 460','2 009','1 424','10 129','8 033','37 442 981','35 383 899'],
        65:['конвертация инструмента','2%','События после отчетной даты']},
    't_tochka': {1:['21 декабря 2026','169 млн 600 тыс.','5,95%','320','2,97%','84,8','50,01%','25 акций','550 млн','заемные средства']}
}

def pdf_from_blob(key,raw):
    s=SOURCES[key]
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BYTES or sha256(raw).hexdigest()!=s['raw_sha256']:
        raise ValueError(f'{key}: raw hash or size')
    if s['format']=='zip':
        with zipfile.ZipFile(BytesIO(raw)) as z:
            p=[i for i in z.infolist() if i.filename.lower().endswith('.pdf') and not i.is_dir()]
            if len(p)!=1 or not 0<p[0].file_size<=MAX_BYTES:
                raise ValueError(f'{key}: archive must contain one bounded PDF')
            pdf=z.read(p[0])
    else: pdf=raw
    if not pdf.startswith(b'%PDF-') or sha256(pdf).hexdigest()!=s['pdf_sha256']:
        raise ValueError(f'{key}: PDF hash')
    return pdf

def verify_pages(key,pdf,extract=None):
    if extract is None:
        extract=lambda b: subprocess.run(['pdftotext','-layout','-','-'],input=b,stdout=subprocess.PIPE,check=True,timeout=60).stdout.decode()
    pages=extract(pdf).split('\f')
    for n,markers in MARKERS[key].items():
        if len(pages)<n:
            raise ValueError(f'{key}: missing PDF page {n}')
        normalized=' '.join(pages[n-1].split()).casefold()
        for marker in markers:
            if marker.casefold() not in normalized:
                raise ValueError(f'{key}: missing marker on page {n}')

def ordinary(owner,perpetual,pref,expected):
    answer=owner-perpetual-pref
    if answer!=expected:
        raise ValueError('ordinary profit arithmetic mismatch')
    return answer

def mbnk_historical():
    # 9M pdf pp5–6 are scanned; owner balances are exact-hash manual reviewed rows,
    # not a native-text extraction. 9M p44–46 and FY p67–68 native-note checks.
    now=ordinary(12140,2009,2,10129)
    previous=ordinary(9460,1424,3,8033)
    annual=ordinary(14431,3124,3,11304)
    ttm=annual+now-previous
    owner_ttm=14431+12140-9460
    book_now=129267-19500
    book_prior=122238-19500
    roe=Decimal(ttm)*200/Decimal(book_now+book_prior)
    return dict(issuer=MBNK,ticker='MBNK',period_end='2026-09-30',
        unit='RUB million unless explicitly labelled shares or percent',scope='summarized consolidated disclosure; not verified complete IFRS',
        fy2025=dict(owner_profit=14431,perpetual_coupon=3124,preferred_dividend=3,ordinary_profit=annual,
                    weighted_average_ordinary_shares=35902901,unsettled_share_rights=397590,
                    unsettled_cash_settled_phantom_shares=201562),
        nine_month_2026=dict(owner_profit=12140,perpetual_coupon=2009,preferred_dividend=2,ordinary_profit=now,
             owner_equity=129267,perpetual_equity=19500,owner_equity_ex_perpetual=book_now,
             weighted_average_ordinary_shares=37442981,issued_ordinary_shares=37526637,issued_preferred_shares=600,
             nominal_per_share_rub=500,issued_less_weighted_average=37526637-37442981),
        nine_month_2025=dict(owner_profit=9460,perpetual_coupon=1424,preferred_dividend=3,ordinary_profit=previous,
             owner_equity=122238,perpetual_equity=19500,owner_equity_ex_perpetual=book_prior,
             weighted_average_ordinary_shares=35383899),
        historical_ttm=dict(owner_profit=owner_ttm,ordinary_profit=ttm,
             historical_roe_proxy_pct=str(roe.quantize(Decimal('0.01')))),
        source_refs=[dict(SOURCES[k]) for k in ('mbnk_fy','mbnk_9m')],
        limitations=['owner equity excluding perpetuities still includes preferred rights; no common book asserted',
           'issued shares and weighted average shares differ; no current issued net treasury or diluted share count asserted',
           'IAS33 no potential EPS-dilutive shares is not a forecast of economic dilution; FY share rights and 9M convertible subordinate loan require review',
           'two-point historical ordinary ROE proxy is not normalized, forward ROE, or management ROE',
           'basis and regulatory capital constraints remain incomplete; no sustainable payout inferred'],
        blockers=['summarized_disclosure','preferred_capital_claim_unresolved','current_net_share_count_and_dilution_unresolved',
                  'regulatory_payout_capacity_unresolved','normalized_forward_roe_unresolved'],
        verified_fair_value_rub=None,approved=False,eligible=False)

def structural_event():
    return dict(issuer=T,ticker='T',event_date='2026-12-21',event_type='completed_acquisition_and_share_issue',
        target='AO Tochka',target_stake_pct=100,deal_amount_rub_million=84800,
        issued_to_catalytic=169600000,additional_preemption_shares=25,
        issue_price_rub=320,stake_paid_in_shares_pct=64,issuer_reported_issue_as_pct_new_total='5.95',
        issuer_estimated_effective_dilution_pct_new_total='2.97',issuer_estimated_effective_additional_shares=84800000,
        acquired_remaining_stake_pct=36,cash_financed_with_borrowings=True,
        maximum_issue_shares_previously_approved=550000000,unplaced_shares_cancellation_planned=True,
        source_ref=dict(SOURCES['t_tochka']),
        blocker='post_reporting_acquisition_and_share_issue_requires_pro_forma',
        limitations=['issue price is transaction consideration not fair value',
           'issuer estimate excluding quasi-treasury differs from legal gross issuance; no exact net-current denominator asserted',
           'cash funding amount, rate, acquired balance sheet and attributable post-close earnings require reconciliation',
           'no estimates of acquisition synergies or normalized forward earnings'],
        verified_fair_value_rub=None,approved=False,eligible=False)

def build(blobs,as_of,extract=None):
    if as_of<date(2026,12,21):
        raise ValueError('as-of predates published event; no future leakage')
    if set(blobs)!=set(SOURCES):
        raise ValueError('exact source set required')
    for key in SOURCES:
        verify_pages(key,pdf_from_blob(key,blobs[key]),extract=extract)
    return dict(research_only=True,trading_enabled=False,as_of=as_of.isoformat(),rows=[mbnk_historical(),structural_event()],
                summary=dict(source_count=3,historical_ordinary_profit_issuers=1,structural_blockers=1,verified_valuations=0))

def network_blob(key,cache):
    import requests
    from ..cashflows.raw_source_cache import acquire
    s=SOURCES[key]
    def download():
        with requests.get(s['url'],timeout=(10,60),stream=True) as resp:
            resp.raise_for_status()
            chunks=[]; size=0
            for chunk in resp.iter_content(64*1024):
                size+=len(chunk)
                if size>MAX_BYTES: raise ValueError('source too large')
                chunks.append(chunk)
            return b''.join(chunks)
    return acquire(s['raw_sha256'],MAX_BYTES,cache/(key+'.raw'),download,role='bank-ownership-events')

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--as-of',required=True,type=date.fromisoformat)
    p.add_argument('--cache',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    a=p.parse_args()
    a.cache.mkdir(parents=True,exist_ok=True)
    out=build({key:network_blob(key,a.cache) for key in SOURCES},a.as_of)
    a.output.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
    print('BANK OWNERSHIP EVENT RESEARCH',out['summary'])

if __name__=='__main__':main()

