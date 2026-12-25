"""Read-only portfolio-wide issuer dossiers; no ranking, orders or verified valuations."""
import argparse
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re

from .manual_filing_report import DEFAULT_EVIDENCE, review, require_paper
from .held_primary_source_pilot import UWGN, UWGN_HASH, VTB, VTB_PDF
from .fresh_primary_sources import CATALOG

# Identity-bound research templates, not a sector classification authority.
ROUTES={
 'regulated_grid': 'MRKP:5260200603 MRKU:6671163413 MRKV:6450925977 MSRS:5036065113',
 'power_generation_or_integrated': 'UPRO:8602067092 SLEN:6500000024 MSNG:7705035012 ELFV:6671156423',
 'oil_gas': 'RNFT:7717133960 SIBN:5504036333 GAZP:7736050003',
 'mining_metals_chemicals': 'GMKN:8401005730 PLZL:7703389295 UGLD:7424024375 SELG:1402047184 PHOR:7736216869 ENPG:3906382033',
 'agriculture': 'GCHE:7718560636',
 'transport': 'NMTP:2315004404 TRNFP:7706061801 AFLT:7712040126',
 'industrial': 'UWGN:7705522866 SVAV:3528079131 PRFN:7447014976',
 'consumer': 'VSEH:3300010559 FIXR:7743462664 BELU:7705634425 HNFG:5047265516',
 'technology': 'YDEX:3900019850 ASTR:7726476459 BTBR:9718151838 DATA:9717163245 IVAT:1683020450',
 'healthcare': 'MDMG:3900026494 OZPH:6320080729',
 'bank_or_bank_group': 'SBER:7707083893 VTBR:7702070139 MBNK:7702045051 DOMRF:7729355614 T:2540283195',
 'financial_or_holding': 'MGKL:7707600245 SFIN:6164077483',
}
ROUTE_BY_KEY={(t,'INN:'+i):r for r,l in ROUTES.items() for t,i in (x.split(':') for x in l.split())}
CORP='revenue profit cfo cash_capex cash debt equity'
REQUIRED={r:CORP.split() for r in ROUTES}
REQUIRED['bank_or_bank_group']=['profit','equity']
REQUIRED['financial_or_holding']=['profit','equity']
DRIVERS={
 'regulated_grid':'tariff_orders volume cash_capex net_debt tax',
 'power_generation_or_integrated':'generation volume realized_power_price fuel_cost capex',
 'oil_gas':'realized_oil_gas_price volumes taxes unit_cost capex debt',
 'mining_metals_chemicals':'realized_commodity_price volumes currency input_cost capex debt',
 'agriculture':'price volumes input_cost biological_assets working_capital',
 'transport':'traffic yield lease_liabilities fleet_capex regulatory_tariff_if_applicable',
 'industrial':'orders utilization margin fleet_or_inventory_cashflow capex',
 'consumer':'same_store_sales gross_margin leases inventory working_capital',
 'technology':'segment_revenue organic_growth margin dilution',
 'healthcare':'volumes realized_price margin capacity capex',
 'bank_or_bank_group':'common_equity ordinary_profit normalized_roe credit_cost regulatory_capital payout_capacity share_classes',
 'financial_or_holding':'subsidiary_values parent_debt liquidity credit_risk distribution_capacity minority_interests',
}
LEADS={'INN:7705522866':{'listing':'https://www.uniwagon.com/about/dopolnitelnye-materiali/otchetnost/',
 'latest_consolidated':'https://www.uniwagon.com/media/documents/NPK_OVK_IFRS_Cons_FS_6m_2026_v3.pdf',
 'period':'2026-06-30','basis':'IFRS interim consolidated, not RAS 9M'},
 'INN:7702070139':{'listing':'https://www.vtb.ru/ir/statements/results/',
 'latest_consolidated':'https://www.vtb.ru/media-files/vtb.ru/sitepages/ir/statements/results/rus-vtb-group-ifrs-as-of-30-september-2026.pdf',
 'period':'2026-09-30','basis':'issuer listing, PDF not yet fetched; IFRS 9M'},
}

def valid_record(r,cutoff):
    try:
        if type(r['year']) is not int or r['months'] not in (3,6,9,12):return False
        end=date(r['year'],r['months'],monthrange(r['year'],r['months'])[1])
        seen=date.fromisoformat(r['source']['retrieved_at'][:10])
        return end<=seen<=cutoff and all(re.fullmatch('[a-f0-9]{64}',s) for s in (r['source']['sha256'],r['pdf_sha256']))
    except (ValueError,TypeError,KeyError):return False

def value(record,metric,prior=False):
    a=record.get('observations',{}).get(metric,{})
    n=a.get('prior' if prior else 'value')
    if type(n) is not int or a.get('scale') not in (0,3,6,9) or a.get('currency') not in ('RUB','USD','EUR','CNY'):raise ValueError('missing or invalid metric: '+metric)
    return D(n)*10**a['scale'],a['currency']

def capex(record,prior=False):
    c,cur=value(record,'cash_capex')
    method=record['observations']['cash_capex'].get('method')
    keys={'negative sum of combined':['combined'],'negative sum of intangibles,ppe':['intangibles','ppe']}.get(method)
    if not keys:raise ValueError('unreviewed capex construction')
    xs=[value(record,k,prior) for k in keys]
    if any(v>0 or u!=cur for v,u in xs):raise ValueError('capex sign or currency')
    total=-sum(v for v,_ in xs)
    if not prior and total!=c:raise ValueError('capex reconciliation')
    return total,cur

def usable(r):
    return r.get('ifrs_indicator') is True and bool(r.get('identity_candidate')) and not r.get('issues')

def archive_cash_ttm(docs,latest):
    if len(latest)!=1:return None
    key,r=latest[0]
    if not usable(r):return None
    try:
        c,u=value(r,'cfo');x,v=capex(r)
        if u!=v:raise ValueError('currency mismatch')
        keys=[key]
        if r['months']!=12:
            annual=[(k,z) for k,z in docs if z['year']==r['year']-1 and z['months']==12]
            if len(annual)!=1 or not usable(annual[0][1]):return None
            k,a=annual[0]
            prev,pu=value(r,'cfo',True);prev_x,pxu=capex(r,True)
            ac,au=value(a,'cfo');ax,axu=capex(a)
            if set([u,pu,pxu,au,axu])!={u}:return None
            c=ac+c-prev;x=ax+x-prev_x;keys.insert(0,k)
        if x<0:return None
        return dict(cfo=str(c),purchases=str(x),cfo_less_purchases=str(c-x),currency=u,sources=keys,
                    status='archive_candidate_only',approved=False,eligible=False)
    except (ValueError,KeyError,ArithmeticError):return None

def build(state,paper,cutoff,review_evidence):
    require_paper(paper)
    if date.fromisoformat(paper['observed_at'][:10])>cutoff:raise ValueError('future portfolio')
    if any(r.get('approved') is not False or r.get('eligible') is not False for r in state['progress'].values()):raise ValueError('archive approval')
    grouped=defaultdict(list);idx=defaultdict(list)
    for k,r in state['progress'].items():
        if valid_record(r,cutoff):grouped[r['issuer']].append((k,r))
    for i in state['index']:idx[i['issuer']].append(i)
    manual=review(state,review_evidence,paper,cutoff)
    reviewed={r['issuer']:r for r in manual['reviewed_issuers']}
    holdings=defaultdict(list)
    for t,p in paper['book']['positions'].items():
        q=D(str(p['qty']));mark=D(str(p['mark']))
        if not q.is_finite() or not mark.is_finite() or q==0 or mark<=0:raise ValueError('invalid paper holdings')
        holdings[p.get('issuer') or 'unmapped:'+t].append((t,p,abs(q)*mark))
    total=sum(v for ps in holdings.values() for _,_,v in ps)
    rows=[]
    for issuer,ps in holdings.items():
        docs=grouped[issuer];period=max(((r['year'],r['months']) for _,r in docs),default=None)
        latest=[(k,r) for k,r in docs if (r['year'],r['months'])==period]
        end=date(*period,monthrange(*period)[1]) if period else None
        fresh=end is not None and 0<=(cutoff-end).days<=210
        routes={ROUTE_BY_KEY.get((t,issuer)) for t,_,_ in ps}
        route=next(iter(routes)) if len(routes)==1 else None
        required=REQUIRED.get(route,[])
        single=latest[0][1] if len(latest)==1 else {}
        observed=set(single.get('observations',{}))
        cash_pair=any({'cfo','cash_capex'}<=r.get('observations',{}).keys() for _,r in latest)
        financial=route in ('bank_or_bank_group','financial_or_holding')
        mismatch=financial and any(re.search(r'(?i)\bfcf\b|свободн\w* денежн\w* поток',p.get('reason','')) for _,p,_ in ps)
        gross=sum(v for _,_,v in ps)
        m=reviewed.get(issuer,{})
        current_manual=m.get('latest',{});manual_ttm=m.get('provisional_ttm') if (current_manual.get('year'),current_manual.get('months'))==period and fresh and not financial else None
        ttm=None if financial or not fresh or not route or manual_ttm else archive_cash_ttm(docs,latest)
        missing=sorted(set(required)-observed)
        action=('discover_classification' if not route else 'fetch_latest_primary' if not period or not fresh else
                'resolve_duplicate_filing' if len(latest)!=1 else 'bank_capital_and_earnings' if financial else
                'independent_perimeter_and_forecast' if manual_ttm else 'review_primary_and_cash_bridge' if ttm else
                'reconcile_primary_pages')
        rows.append(dict(issuer=issuer,name=idx[issuer][0].get('name') if len(idx[issuer])==1 else None,tickers=sorted(t for t,_,_ in ps),
                         position_count=len(ps),gross_mark_rub=str(gross),gross_weight_pct=str(gross/total*100) if total else None,
                         route_candidate=route,route_verified=False,archive_doc_count=len(docs),latest_period=end.isoformat() if end else None,
                         fresh_archive=fresh,candidate_keys=[k for k,_ in latest],archive_issues=sorted({x for _,r in latest for x in r.get('issues',[])}),
                         archive_cash_pair=cash_pair,required_archive_fields=required,missing_archive_fields=missing,
                         forward_drivers_required=DRIVERS.get(route,'group_sector_scope').split(),manual_cash_ttm=manual_ttm,
                         archive_cash_ttm=ttm,fcf_reason_requires_review=mismatch,next_action=action,
                         source_discovery_lead=LEADS.get(issuer),approved=False,eligible=False,valuation_packet_ready=False))
    rows.sort(key=lambda r:(-D(r['gross_mark_rub']),r['issuer']))
    summary=dict(positions=sum(r['position_count'] for r in rows),issuers=len(rows),gross_mark_rub=str(total),
             with_archive=sum(r['position_count'] for r in rows if r['archive_doc_count']),
             fresh_archive=sum(r['position_count'] for r in rows if r['fresh_archive']),
             latest_cash_pair=sum(r['position_count'] for r in rows if r['archive_cash_pair']),
             routed=sum(r['position_count'] for r in rows if r['route_candidate']),
             bank_or_holding_fcf_review=sum(r['position_count'] for r in rows if r['fcf_reason_requires_review']),
             manual_cash_ttm=sum(bool(r['manual_cash_ttm']) for r in rows),
             archive_cash_ttm=sum(bool(r['archive_cash_ttm']) for r in rows),
             verified_valuations=0,actions=dict(Counter(r['next_action'] for r in rows)))
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),paper_observed_at=paper['observed_at'],summary=summary,rows=rows,
                limitations=['routing candidates, no verified group classification','fresh refers to period age, not independent publication review',
                             'cash proxy is CFO less reported acquisition rows, not distributable FCFF','no price, trade, or valuation approval'])

def attach_recovered(result,recovered):
    require_paper(recovered)
    if recovered['as_of']!=result['as_of']:raise ValueError('recovery date mismatch')
    found={}
    for r in recovered['rows']:
        if r.get('approved') is not False or r.get('eligible') is not False or r.get('valuation_packet_ready') is not False:raise ValueError('unexpected recovery approval')
        if r['issuer'] in found:raise ValueError('duplicate recovered issuer')
        found[r['issuer']]=r
    for row in result['rows']:
        extra=found.get(row['issuer'])
        if extra is None:continue
        row['primary_pilot_status']=extra['status']
        if extra['status']=='primary_interim_recovered_qualified_review':
            if (row['issuer']!='INN:7705522866' or extra.get('source_url')!=UWGN or extra.get('pdf_sha256')!=UWGN_HASH
                    or extra.get('review_qualified') is not True or extra.get('period_end')!='2026-06-30'
                    or not 0<=(date.fromisoformat(result['as_of'])-date(2026,6,30)).days<=210):raise ValueError('recovered source metadata')
            row['next_action']='resolve_qualified_disclosure_and_annual_bridge'
        elif extra['status']=='primary_annual_recovered_stale':
            if row['issuer']!='INN:7702070139' or extra.get('period_end')!='2025-12-31' or extra.get('source_url')!=VTB or extra.get('pdf_sha256')!=VTB_PDF:raise ValueError('VTB recovery metadata')
            if not row['fresh_archive']:row['next_action']='fetch_newer_primary_bank_report'
        elif extra['status']=='primary_cash_bridge_only':
            row['next_action']='review_forward_cash_bridge_and_sector_drivers'
    result['summary']['actions']=dict(Counter(r['next_action'] for r in result['rows']))
    result['summary']['with_archive_or_recovered_primary']=sum(r['position_count'] for r in result['rows'] if r['archive_doc_count'] or r.get('primary_pilot_status') in ('primary_interim_recovered_qualified_review','primary_annual_recovered_stale'))
    result['summary']['fresh_archive_or_recovered_primary']=sum(r['position_count'] for r in result['rows'] if r['fresh_archive'] or r.get('primary_pilot_status')=='primary_interim_recovered_qualified_review')
    return result

def attach_fresh(result, fresh):
    require_paper(fresh)
    if fresh['as_of']!=result['as_of']:raise ValueError('fresh source date mismatch')
    cutoff=date.fromisoformat(result['as_of'])
    catalog={r['ticker']:r for r in json.loads(CATALOG.read_text())}
    found={}
    for r in fresh['rows']:
        if r.get('approved') is not False or r.get('eligible') is not False or r.get('valuation_packet_ready') is not False:raise ValueError('fresh source approval')
        if r['ticker']=='YDEXFY' or r['status']=='blocked':continue
        spec=catalog.get(r['ticker'])
        if spec is None or any(r.get(k)!=spec[k] for k in ('issuer','period','url','raw_sha256','pdf_sha256','reviewed','partial','scale','currency')):raise ValueError('fresh source metadata mismatch')
        if not date.fromisoformat(r['reviewed'])<=cutoff or not 0<=(cutoff-date.fromisoformat(r['period'])).days<=210:raise ValueError('fresh source age')
        expected='primary_partial_disclosure_only' if spec['partial'] else 'primary_historical_fields_only'
        if r['status']!=expected or set(r.get('fields',{}))!=set(spec['fields']):raise ValueError('fresh source fields or status')
        if r['issuer'] in found:raise ValueError('duplicate current source')
        found[r['issuer']]=r
    for row in result['rows']:
        r=found.get(row['issuer'])
        if not r or r['ticker'] not in row['tickers']:continue
        if row['latest_period'] and row['latest_period']>r['period']:continue
        row['fresh_recovered_period']=r['period'];row['fresh_recovered_status']=r['status']
        row['fresh_recovered_fields']=sorted(r['fields']);row['fresh_recovered_url']=r['url']
        row['next_action']=('review_partial_disclosure' if r['partial'] else 'bank_capital_and_earnings' if row['route_candidate']=='bank_or_bank_group' else 'review_historical_inputs_and_forward_drivers')
    def has_base(r):
        return r['fresh_archive'] or r.get('primary_pilot_status')=='primary_interim_recovered_qualified_review'
    def has_extra(r):
        return r.get('fresh_recovered_status') in ('primary_historical_fields_only','primary_partial_disclosure_only')
    s=result['summary']
    s['fresh_new_recovered_sources']=sum(r['position_count'] for r in result['rows'] if has_extra(r))
    s['fresh_new_partial_sources']=sum(r['position_count'] for r in result['rows'] if r.get('fresh_recovered_status')=='primary_partial_disclosure_only')
    s['fresh_period_sources_including_partial']=sum(r['position_count'] for r in result['rows'] if has_base(r) or has_extra(r))
    s['fresh_period_sources_excluding_new_partial']=sum(r['position_count'] for r in result['rows'] if has_base(r) or r.get('fresh_recovered_status')=='primary_historical_fields_only')
    s['actions']=dict(Counter(r['next_action'] for r in result['rows']))
    return result

def main():
    p=argparse.ArgumentParser()
    for k in ('state','paper','output'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--recovered',type=Path);p.add_argument('--fresh',type=Path)
    a=p.parse_args();s=a.state.read_bytes();u=a.paper.read_bytes()
    r=build(json.loads(s),json.loads(u),a.as_of,json.loads(DEFAULT_EVIDENCE.read_text()))
    r['state_sha256']=sha256(s).hexdigest();r['paper_sha256']=sha256(u).hexdigest()
    if a.recovered:
        raw=a.recovered.read_bytes();attach_recovered(r,json.loads(raw));r['recovered_sha256']=sha256(raw).hexdigest()
    if a.fresh:
        raw=a.fresh.read_bytes();attach_fresh(r,json.loads(raw));r['fresh_sha256']=sha256(raw).hexdigest()
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,default=str)+'\n')
    print('HELD FUNDAMENTAL COVERAGE',r['summary'],flush=True)

if __name__=='__main__':main()
