"""Consolidate independent held-issuer research, never approve a valuation.
Evidence is retained separately by source/unit/scope; no synthetic valuation score.
"""
import argparse
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re
from .held_primary_source_pilot import UWGN, UWGN_HASH

HERE=Path(__file__).parent
FILES={
 'fresh':'fresh-primary-sources.json','primary':'held-primary-source-pilot.json',
 'cash':'held-cash-bridge.json','large':'large-issuer-cash-debt.json',
 'financial':'held-financial-sector.json','grid_cash':'grid-cashflow-forecast.json',
 'grid_balance':'grid-valuation-inputs.json','ocr':'portfolio-ocr-review.json','priority':'priority-corporate-cash.json','remaining':'remaining-corporate-sources.json','annual':'annual-cash-bridges.json'}
CATALOGS={'fresh':'fresh_primary_catalog_2026_12_25.json','cash':'held_cash_bridge_catalog_2026_12_25.json',
 'large':'large_issuer_cash_debt_catalog.json','financial':'held_financial_sector_catalog.json','priority':'priority_corporate_catalog.json'}
CURRENT={'cash':'historical_primary_rows','large':'historical_primary_rows','financial':'historical_financial_inputs'}

def assert_research(r):
    if r.get('research_only') is not True or r.get('trading_enabled') is not False:raise ValueError('not read-only research')
    # Fail closed on any promotion buried in the artifact, not just top-level flags.
    def walk(v):
        if isinstance(v,dict):
            for k,x in v.items():
                if k in ('approved','eligible','valuation_packet_ready','forecast_verified','perimeter_verified') and x is not False:raise ValueError('unexpected approval '+k)
                if k=='verified_valuations' and (type(x) is not int or x!=0):raise ValueError('unexpected valuations')
                walk(x)
        elif isinstance(v,list):
            for x in v:walk(x)
    walk(r)

def row_date(y,m):
    return date(int(y),int(m),monthrange(int(y),int(m))[1]).isoformat()

def num(v):
    x=D(str(v))
    if not x.is_finite():raise ValueError('nonfinite number')
    return x

def verify_numeric(v):
    if not isinstance(v,dict) or not v:raise ValueError('missing numeric fields')
    for x in v.values():
        values=x if isinstance(x,list) else [x]
        if not values:raise ValueError('empty field')
        for a in values:num(a)
    return v

def source_ref(state,key,issuer,ticker,s=None):
    a=state['progress'][key]
    if a['issuer']!=issuer or a['ticker']!=ticker or a.get('approved') is not False or a.get('eligible') is not False:raise ValueError('archive identity or approval')
    if s is not None and (s['source']['url']!=a['source']['url'] or s['source']['sha256']!=a['source']['sha256'] or s['pdf_sha256']!=a['pdf_sha256']):raise ValueError('archive revision conflict')
    return dict(key=key,period=row_date(a['year'],a['months']),url=a['source']['url'],raw_sha256=a['source']['sha256'],pdf_sha256=a['pdf_sha256'])

def verify_pinned(d,s):
    if any(d.get(k)!=s[k] for k in ('ticker','issuer','period','url','raw_sha256','pdf_sha256')):raise ValueError('catalogue mismatch')

def hash_file(path):
    raw=path.read_bytes()
    if len(raw)>12_000_000:raise ValueError('artifact too large')
    return sha256(raw).hexdigest(),json.loads(raw)

def artifact_digest_ok(coverage,name,digest):
    key={'fresh':'fresh_sha256','primary':'recovered_sha256'}.get(name)
    if key and coverage.get(key)!=digest:raise ValueError('coverage source hash mismatch')

def stamp(kind,period,refs,fields,unit,ttm=None,status=None,limitations=None):
    out=dict(kind=kind,period=period,source_refs=refs,fields=verify_numeric(fields),unit=unit,status=status,limitations=limitations or [])
    if ttm is not None:out['historical_ttm']=verify_numeric(ttm)
    return out

def rows_from(name,data,state,coverage):
    pairs=[]
    if name=='annual':
        from .annual_cash_bridges import source_check, derived, roll, document_currency, field_name
        specs={(s['ticker'],s['period']):s for s in json.loads((HERE/'annual_cash_bridge_catalog.json').read_text())}
        good={}
        for d in data['documents']:
            if d.get('status')=='blocked':continue
            k=(d['ticker'],d['period']);spec=specs[k]
            if k in good:raise ValueError('duplicate annual bridge source')
            verify_pinned(d,spec);source_check(spec,state,date.fromisoformat(data['as_of']))
            if d.get('basis')!=spec['basis'] or d['status']!='historical_primary_rows':raise ValueError('annual scope')
            expected=set(spec.get('fields',{})) or {k for loc in spec['ocr_large']['ocr'].values() for k in loc['rows']}
            currency=document_currency(spec);f=field_name(currency)
            if d.get('currency','RUB')!=currency or f not in d or any(field_name(other) in d for other in ('RUB','USD') if other!=currency):raise ValueError('annual document currency mismatch')
            fields=verify_numeric(d[f])
            if set(fields)!=expected or any(not isinstance(v,list) or len(v)!=2 for v in fields.values()):raise ValueError('annual fields')
            good[k]={**d,'currency':currency,f:{k:[num(x) for x in v] for k,v in fields.items()}}
        seen=set()
        for r in data['issuers']:
            if r.get('status')=='blocked':continue
            t=r['ticker'];k=(t,r['period'])
            if t in seen:raise ValueError('duplicate rolling issuer')
            seen.add(t);b=good[k];a=good[t,'2025-12-31'];spec=specs[k]
            if r['issuer']!=b['issuer'] or r['basis']!=b['basis'] or r['status']!='historical_cash_bridge_only':raise ValueError('annual issuer scope')
            currency=document_currency(spec);f=field_name(currency);ttf=field_name(currency,'ttm')
            if a['currency']!=currency or b['currency']!=currency or r.get('currency','RUB')!=currency or f not in r or ttf not in r or any(field_name(other,prefix) in r for other in ('RUB','USD') if other!=currency for prefix in ('fields','ttm')):raise ValueError('annual bridge currency mismatch')
            fields={k:[num(x) for x in v] for k,v in r[f].items()}
            tt={k:num(v) for k,v in r[ttf].items()}
            if fields!=derived(b[f]) or tt!=roll(a[f],b[f],a['currency'],b['currency']):raise ValueError('annual bridge arithmetic')
            refs=[{k:d[k] for k in ('period','url','raw_sha256','pdf_sha256')} for d in (a,b)]
            kind={'limited_disclosure':'limited_scope_historical','qualified_disclosure':'qualified_historical'}.get(b['basis'],'primary_historical')
            pairs.append((r['issuer'],t,stamp(kind,r['period'],refs,r[f],currency+' million',r[ttf],r['status'],spec['limitations'])))
        return pairs
    if name=='remaining':
        specs={s['ticker']:s for s in json.loads((HERE/'remaining_corporate_catalog.json').read_text())}
        seen=set()
        for d in data['rows']:
            if d.get('status')=='blocked':continue
            t=d['ticker'];s=specs[t]
            if t in seen:raise ValueError('duplicate current document')
            seen.add(t);verify_pinned(d,s)
            a=source_ref(state,s['key'],s['issuer'],t)
            if any(a[k]!=s[k] for k in ('period','url','raw_sha256','pdf_sha256')):raise ValueError('state revision conflict')
            if d['currency']!=s['currency'] or d['basis']!=s['basis'] or d['status']!='historical_'+s['basis']:raise ValueError('presentation currency or scope')
            fields=verify_numeric(d['fields_million'])
            if not set(s['fields'])<=set(fields) or any(not isinstance(v,list) or len(v)!=2 for v in fields.values()):raise ValueError('missing current/prior row')
            vals={k:[num(x) for x in v] for k,v in fields.items()}
            if 'cfo' in vals:
                p=vals.get('purchases') or [a+b+c for a,b,c in zip(vals['ppe'],vals['intangibles'],vals.get('creation_intangibles',[D(0),D(0)]))]
                if vals['cfo_less_reported_purchases']!=[a+b for a,b in zip(vals['cfo'],p)]:raise ValueError('cash bridge')
            if t=='RNFT':
                if vals['potentially_callable_debt']!=[D(114428),D(42509)] or vals['short_debt_if_reclassified']!=[a+b for a,b in zip(vals['short_debt'],vals['potentially_callable_debt'])] or vals['long_debt_if_reclassified']!=[a-b for a,b in zip(vals['long_debt'],vals['potentially_callable_debt'])]:raise ValueError('qualified debt reclassification')
            kind={'results_excerpt':'limited_scope_historical','summary_rows':'limited_scope_historical','native_rows':'primary_historical','reviewed_scan_rows':'primary_historical','qualified_rows':'qualified_historical'}[s['basis']]
            pairs.append((d['issuer'],t,stamp(kind,d['period'],[a],fields,s['currency']+' million',status=d['status'],limitations=s['limitations'])))
        return pairs
    if name in CATALOGS:
        specs=json.loads((HERE/CATALOGS[name]).read_text())
        by_key={(s['ticker'],s['period']):s for s in specs}
        docs=data['rows'] if name=='fresh' else data['documents']
        success={}
        for d in docs:
            if d.get('status')=='blocked':continue
            k=(d['ticker'],d['period']);spec=by_key[k]
            if k in success:raise ValueError('duplicate document')
            verify_pinned(d,spec)
            if 'key' in spec:
                a=source_ref(state,spec['key'],spec['issuer'],spec['ticker'])
                for field in ('period','url','raw_sha256','pdf_sha256'):
                    if a[field]!=spec[field]:raise ValueError('state revision conflict')
            if name=='fresh':
                expected='primary_partial_disclosure_only' if spec['partial'] else 'primary_historical_fields_only'
                if d['status']!=expected or set(d['fields'])!=set(spec['fields']):raise ValueError('fresh source field/scope mismatch')
            elif name=='priority':
                status={'partial_redacted':'partial_redacted_confirmed','qualified_disclosure':'historical_qualified','limited_disclosure':'historical_disclosure_limited','native_ifrs_historical':'historical_primary_rows'}[spec['basis']]
                if d.get('basis')!=spec['basis'] or d['status']!=status:raise ValueError('priority disclosure basis')
            elif d['status']!=CURRENT[name]:raise ValueError('unexpected document status')
            success[k]=d
        if name=='fresh':
            for (ticker,period),d in success.items():
                if ticker=='YDEXFY':continue
                spec=by_key[ticker,period];ref={k:d[k] for k in ('period','url','raw_sha256','pdf_sha256')}
                if spec['partial']:
                    pairs.append((d['issuer'],ticker,dict(kind='partial_disclosure',period=period,source_refs=[ref],fields={},unit='none',status=d['status'],limitations=d.get('limitations',[]))));continue
                refs=[ref];ttm=d.get('historical_ttm')
                if ttm is not None:
                    a=success.get(('YDEXFY','2025-12-31'))
                    if ticker!='YDEX' or not a:raise ValueError('unproven annual bridge')
                    refs.append({k:a[k] for k in ('period','url','raw_sha256','pdf_sha256')})
                    raw_tt={k:num(a['fields'][k][0])+num(d['fields'][k][0])-num(d['fields'][k][1]) for k in ('revenue','operating_profit','owner_profit','cfo','purchases')}
                    raw_tt['cfo_less_purchases']=raw_tt['cfo']+raw_tt['purchases']
                    if {k:num(v) for k,v in ttm.items()}!=raw_tt:raise ValueError('fresh TTM bridge')
                pairs.append((d['issuer'],ticker,stamp('primary_historical',period,refs,d['fields'],f"RUB x 10^{spec['scale']}",ttm,d['status'],d.get('limitations'))))
            return pairs
        for r in data['issuers']:
            if r.get('status')=='blocked':continue
            k=(r['ticker'],r['period']);d=success[k]
            if r['issuer']!=d['issuer'] or r['fields_rub_million']!=d['fields_rub_million']:raise ValueError('issuer/document mismatch')
            refs=[{k:d[k] for k in ('period','url','raw_sha256','pdf_sha256')}]
            ttm=r.get('historical_ttm_rub_million') or r.get('ttm_rub_million')
            if ttm:
                a=success.get((r['ticker'],'2025-12-31'))
                if a is None:raise ValueError('missing annual bridge')
                refs.append({k:a[k] for k in ('period','url','raw_sha256','pdf_sha256')})
                for k,v in ttm.items():
                    x=a['fields_rub_million'][k];y=d['fields_rub_million'][k]
                    if num(v)!=num(x[0])+num(y[0])-num(y[1]):raise ValueError('TTM arithmetic conflict '+k)
            kind='financial_historical' if name=='financial' else 'primary_historical'
            if name=='priority':
                if r.get('basis')!=d['basis'] or r['status']!=d['status']:raise ValueError('issuer disclosure basis')
                if d['basis']=='partial_redacted':
                    if d['fields_rub_million'] or not d.get('current_redacted_labels') or r.get('current_redacted_labels')!=d['current_redacted_labels']:raise ValueError('partial disclosure numerical leak')
                    pairs.append((r['issuer'],r['ticker'],dict(kind='partial_disclosure',period=r['period'],source_refs=refs,fields={},unit='none',status=r['status'],redacted_labels=d['current_redacted_labels'],limitations=r.get('limitations',[]))));continue
                kind={'qualified_disclosure':'qualified_historical','limited_disclosure':'limited_scope_historical','native_ifrs_historical':'primary_historical'}[d['basis']]
            e=stamp(kind,r['period'],refs,r['fields_rub_million'],'RUB million; pct fields are percentages',ttm,r['status'],r.get('limitations'))
            if name=='priority' and r.get('annual_context_rub_million') is not None:
                a=success.get((r['ticker'],'2025-12-31'))
                if a is None or a['fields_rub_million']!=r['annual_context_rub_million']:raise ValueError('annual context revision')
                e['annual_context_only']=dict(fields=verify_numeric(a['fields_rub_million']),source_ref={k:a[k] for k in ('period','url','raw_sha256','pdf_sha256')})
            pairs.append((r['issuer'],r['ticker'],e))
        return pairs
    for r in data['rows']:
        issuer,ticker=r['issuer'],r['ticker']
        if name=='primary':
            if r['status']=='primary_cash_bridge_only':
                refs=[source_ref(state,s['key'],issuer,ticker,s) for s in r['sources']]
                period=max(x['period'] for x in refs)
                pairs.append((issuer,ticker,stamp('primary_historical',period,refs,r['historical_ttm'],r['units'],r['historical_ttm'],r['status'],r.get('limitations'))))
            elif r['status']=='primary_interim_recovered_qualified_review':
                if ticker!='UWGN' or r['source_url']!=UWGN or r['pdf_sha256']!=UWGN_HASH or r.get('review_qualified') is not True:raise ValueError('qualified source identity')
                pairs.append((issuer,ticker,stamp('qualified_historical',r['period_end'],[dict(period=r['period_end'],url=UWGN,pdf_sha256=UWGN_HASH)],r['fields'],r['units'],status=r['status'],limitations=r.get('limitations'))))
        elif name=='grid_cash' and r['status']=='conditional_sensitivity_only':
            refs=[source_ref(state,s['key'],issuer,ticker,s) for s in r['sources']];period=max(x['period'] for x in refs)
            fields=r['historical_ttm_thousand_rub']
            pairs.append((issuer,ticker,stamp('grid_historical',period,refs,fields,'thousand RUB',fields,r['status'],r.get('limitations'))))
        elif name=='grid_balance' and r['status']=='balanced_candidate':
            ref=source_ref(state,r['key'],issuer,ticker,r)
            fields={k:[v['value'],v['prior']] for k,v in r['fields'].items()}
            pairs.append((issuer,ticker,stamp('grid_balance',ref['period'],[ref],fields,r['amount_unit'],status=r['status'],limitations=r.get('limitations'))))
        elif name=='ocr' and r['status']=='two_render_candidate':
            ref=source_ref(state,r['key'],issuer,ticker,r)
            fields={k:[v['value'],v['prior']] for k,v in r['fields'].items()}
            pairs.append((issuer,ticker,stamp('ocr_candidate',ref['period'],[ref],fields,f"{r['currency']} x 10^{r['scale']}",status=r['status'])))
    return pairs

def action(row,kinds,ttm):
    route=row['route_candidate']
    if 'qualified_historical' in kinds:return 'resolve_qualified_disclosure_and_annual_bridge'
    if 'limited_scope_historical' in kinds:return 'resolve_limited_reporting_basis_and_forward_drivers'
    if 'partial_disclosure' in kinds and not kinds & {'primary_historical','financial_historical','grid_historical'}:return 'recover_complete_primary_disclosure'
    if route in ('bank_or_bank_group','financial_or_holding') and kinds & {'financial_historical','primary_historical'}:
        if 'financial_historical' not in kinds:return 'complete_financial_sector_inputs'
        return 'holding_nav_and_segment_reconciliation' if route=='financial_or_holding' else 'verify_common_equity_capital_and_forward_roe'
    if 'grid_historical' in kinds:return 'verify_regional_tariff_volume_opex_forecast'
    if 'grid_balance' in kinds:return 'reconcile_cashflow_and_tariff_drivers'
    if 'primary_historical' in kinds:
        return 'normalize_ttm_and_forward_drivers' if ttm else 'complete_annual_bridge_and_normalize'
    if 'ocr_candidate' in kinds:return 'independent_review_of_ocr_candidates'
    return 'reconcile_primary_pages' if row['effective_period_current'] else 'fetch_latest_primary'

def build(state,coverage,inputs,cutoff):
    assert_research(coverage)
    if coverage['as_of']!=cutoff.isoformat() or date.fromisoformat(coverage['paper_observed_at'][:10])>cutoff:raise ValueError('coverage date mismatch')
    base={};counts=0;total=D(0)
    for r in coverage['rows']:
        if r['issuer'] in base or not r['tickers'] or not all(isinstance(t,str) for t in r['tickers']):raise ValueError('duplicate or invalid coverage identity')
        if type(r['position_count']) is not int or r['position_count']<=0:raise ValueError('position count')
        gross=num(r['gross_mark_rub'])
        if gross<=0:raise ValueError('gross mark')
        counts+=r['position_count'];total+=gross;base[r['issuer']]=r
    if counts!=coverage['summary']['positions'] or total!=num(coverage['summary']['gross_mark_rub']):raise ValueError('coverage totals')
    by_issuer=defaultdict(list);module_status={}
    for name in FILES:
        item=inputs.get(name)
        if item is None:module_status[name]=dict(status='missing');continue
        digest,data=item
        try:
            assert_research(data)
            if name!='ocr' and data['as_of']!=cutoff.isoformat():raise ValueError('artifact date mismatch')
            artifact_digest_ok(coverage,name,digest)
            pairs=rows_from(name,data,state,coverage)
            accepted=[]
            for issuer,ticker,e in pairs:
                if issuer not in base:continue
                row=base[issuer]
                if ticker not in row['tickers']:raise ValueError('ticker/issuer conflict')
                actual=e['period'];age=(cutoff-date.fromisoformat(actual)).days
                latest=max([p for p in (row.get('latest_period'),row.get('fresh_recovered_period')) if p],default=None)
                if not 0<=age<=210 or (latest and actual<latest):continue
                e.update(module=name,artifact_sha256=digest)
                accepted.append((issuer,e))
            for issuer,e in accepted:by_issuer[issuer].append(e)
            module_status[name]=dict(status='consumed',accepted=len(accepted),artifact_sha256=digest)
        except (ValueError,TypeError,KeyError,ArithmeticError) as e:
            module_status[name]=dict(status='rejected',blocker=str(e)[:160],artifact_sha256=digest)
    rows=[]
    for issuer,r in base.items():
        evidence=by_issuer[issuer]
        # Never count an older report as current after a newer exact primary was recovered.
        latest=max([p for p in (r['latest_period'],r.get('fresh_recovered_period'),*[e['period'] for e in evidence]) if p],default=None)
        evidence=[e for e in evidence if e['period']==latest]
        kinds={e['kind'] for e in evidence};ttm=any(e.get('historical_ttm') is not None for e in evidence)
        current=bool(latest and 0<=(cutoff-date.fromisoformat(latest)).days<=210)
        # Exact primary period readiness requires a currently accepted source,
        # not a stale status copied from a missing optional artifact.
        archive_current=bool(r['latest_period'] and 0<=(cutoff-date.fromisoformat(r['latest_period'])).days<=210 and r['latest_period']==latest)
        period_current=bool(current and (archive_current or evidence))
        numeric=bool(kinds & {'primary_historical','financial_historical','grid_historical','grid_balance','qualified_historical','limited_scope_historical'})
        tier=('historical_qualified' if 'qualified_historical' in kinds else 'historical_limited_scope' if 'limited_scope_historical' in kinds else 'historical_primary_numeric' if numeric else
              'partial_primary' if 'partial_disclosure' in kinds else 'ocr_candidate_only' if 'ocr_candidate' in kinds else
              'archive_period_only' if period_current else 'no_current_period')
        row=dict(issuer=issuer,name=r['name'],tickers=r['tickers'],route_candidate=r['route_candidate'],gross_mark_rub=r['gross_mark_rub'],gross_weight_pct=r['gross_weight_pct'],position_count=r['position_count'],effective_period=latest,effective_period_current=period_current,evidence_tier=tier,primary_numeric=numeric,ttm_present=ttm,evidence=evidence,forward_drivers_required=r['forward_drivers_required'],archive_issues=r['archive_issues'],approved=False,eligible=False,valuation_packet_ready=False)
        row['next_action']=action(row,kinds,ttm);rows.append(row)
    rows.sort(key=lambda r:(-num(r['gross_mark_rub']),r['issuer']))
    numeric_rows=[r for r in rows if r['primary_numeric']]
    missing=[r for r in rows if not r['primary_numeric']]
    gross_numeric=sum((num(r['gross_mark_rub']) for r in numeric_rows),D(0))
    summary=dict(issuers=len(rows),positions=counts,gross_mark_rub=str(total),current_period_issuers=sum(r['effective_period_current'] for r in rows),
                 numerical_primary_issuers=len(numeric_rows),numerical_primary_excluding_qualified=sum(r['primary_numeric'] and r['evidence_tier']!='historical_qualified' for r in rows),
                 numerical_primary_excluding_qualified_or_limited=sum(r['evidence_tier']=='historical_primary_numeric' for r in rows),
                 numerical_primary_gross_rub=str(gross_numeric),numerical_primary_gross_pct=str(gross_numeric/total*100 if total else 0),
                 ttm_issuers=sum(r['ttm_present'] for r in rows),tiers=dict(Counter(r['evidence_tier'] for r in rows)),next_actions=dict(Counter(r['next_action'] for r in rows)),verified_valuations=0,
                 unresolved_numeric_priority=[dict(tickers=r['tickers'],gross_mark_rub=r['gross_mark_rub'],next_action=r['next_action']) for r in missing])
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),paper_observed_at=coverage['paper_observed_at'],summary=summary,modules=module_status,rows=rows,
                limitations=['current historical source coverage is not normalized forecast or fair value','qualified and partial disclosure kept separate','priority by gross paper exposure, not a directional signal','no approval or trading change'])

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--state',type=Path,required=True);p.add_argument('--directory',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--as-of',type=date.fromisoformat,required=True)
    a=p.parse_args()
    state_hash,state=hash_file(a.state)
    coverage_hash,cov=hash_file(a.directory/'held-fundamental-coverage.json')
    if cov.get('state_sha256')!=state_hash:raise ValueError('coverage/state hash mismatch')
    inputs={}
    for name,f in FILES.items():
        path=a.directory/f
        if path.is_file():inputs[name]=hash_file(path)
    r=build(state,cov,inputs,a.as_of);r['state_sha256']=state_hash;r['coverage_sha256']=coverage_hash
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,default=str)+'\n')
    print('HELD EVIDENCE LEDGER',{k:v for k,v in r['summary'].items() if k not in ('gross_mark_rub','numerical_primary_gross_rub','unresolved_numeric_priority')});print('LEDGER MODULES',r['modules'])
if __name__=='__main__':main()
