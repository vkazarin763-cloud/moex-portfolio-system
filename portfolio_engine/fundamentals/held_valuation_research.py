"""Issuer-wide valuation research over a reviewed historical evidence ledger.

No packet is inferred from historical cash rows. Conditional scenarios require
separate reviewed, source-linked facts and explicitly hypothetical driver values.
No trade, verified valuation, portfolio ranking, or production state is output.
"""
import argparse
from collections import Counter
from datetime import date
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re

from .held_evidence_ledger import assert_research, num, verify_numeric
from .valuation_engine import bank_value, fcff_equity, sotp_equity

ROUTES = {
    'regulated_grid': 'regulated_grid_fcff',
    'bank_or_bank_group': 'bank_ri_ddm',
    'financial_or_holding': 'holding_sotp_nav',
    'power_generation_or_integrated': 'corporate_fcff',
    'oil_gas': 'corporate_fcff',
    'mining_metals_chemicals': 'corporate_fcff',
    'agriculture': 'corporate_fcff',
    'transport': 'corporate_fcff',
    'industrial': 'corporate_fcff',
    'consumer': 'corporate_fcff',
    'technology': 'corporate_fcff',
    'healthcare': 'corporate_fcff',
}
# The issuer identity matters more than a generic industry label.
OVERRIDES = {('ENPG', 'INN:3906382033'): 'holding_sotp_nav'}
# This research model is only for ordinary shares. Identity-bound known
# preferred holdings cannot be assigned its per-ordinary-share output.
PREFERRED_CLASSES = {('TRNFP','INN:7706061801'), ('SBERP','INN:7707083893')}
DRIVER_OVERRIDES = {
    ('ENPG','INN:3906382033'): ['aluminium_segment','power_segment','associates','currency','parent_debt','minorities'],
    ('MGKL','INN:7707600245'): ['pawn_credit_risk','resale_and_metals_margin','subsidiary_values','parent_debt','minorities'],
    ('SFIN','INN:6164077483'): ['subsidiary_values','parent_debt','liquidity','minorities','distribution_capacity'],
    ('TRNFP','INN:7706061801'): ['regulated_transport_tariff','throughput','cash_opex','pipeline_capex','preferred_share_rights'],
}
FACTS = {
    'corporate_fcff': ['shares','diluted_shares','debt','excess_cash','nonoperating_assets','minorities','other_senior_claims'],
    'regulated_grid_fcff': ['shares','diluted_shares','debt','excess_cash','nonoperating_assets','minorities','other_senior_claims'],
    'bank_ri_ddm': ['shares','diluted_shares','common_book','capital_payout_limit'],
    'holding_sotp_nav': ['shares','diluted_shares','unallocated_debt','unallocated_cash','unallocated_claims'],
}
COMMON_CONFIRMATIONS = ['independent_current_report_review','consolidation_perimeter',
                        'ordinary_and_preferred_class_rights','share_dilution_check','currency_and_unit_bridge',
                        'no_double_counting','forward_driver_review']
CONFIRMATIONS = {
    'corporate_fcff': ['annual_cash_normalization','lease_and_interest_basis','working_capital_and_capex_basis','terminal_cash_sustainability'],
    'regulated_grid_fcff': ['annual_cash_normalization','current_tariff_orders_and_volume','opex_cash_bridge','lease_and_interest_basis','working_capital_and_capex_basis','terminal_cash_sustainability'],
    'bank_ri_ddm': ['common_equity_ex_perpetual_and_preferred','ordinary_profit_basis','normalized_credit_cost','regulatory_capital_capacity','clean_surplus_bridge'],
    'holding_sotp_nav': ['parent_only_debt_and_cash','attributable_ownership','nonoverlapping_segments','segment_valuation_basis','liquidity_and_other_claims'],
}
HYPOTHESES = {
    'corporate_fcff': ['revenue','cash_opex','cash_operating_tax','delta_working_capital','cash_capex','wacc','terminal_next_fcff','growth'],
    'regulated_grid_fcff': ['tariff_revenue','other_revenue','cash_opex','cash_operating_tax','delta_working_capital','cash_capex','wacc','terminal_next_fcff','growth'],
    'bank_ri_ddm': ['roe','payout','terminal_roe','growth','cost_of_equity'],
    'holding_sotp_nav': ['parts'],
}
HISTORICAL = {
    'corporate_fcff': ['revenue','operating_profit','group_profit','owner_profit','profit','cfo','purchases','cash_purchases','ppe','intangibles',
                      'reported_purchase_rows','cfo_less_purchases','cfo_less_reported_purchases','creation_intangibles','after_purchases','cash_after_reported_purchases_and_interest',
                      'cfo_less_purchases_and_separate_payments','cfo_less_purchases_and_financing_lease_payments','cfo_less_purchases_and_lease_principal','cfo_less_purchases_ex_customer_advance_changes','cfo_less_purchases_ex_three_working_capital_changes','cfo_less_purchases_and_financing_payments','cfo_less_purchases_and_construction_principal','cfo_less_purchases_exploration_and_lease','construction_principal','exploration',
                      'cash','long_debt','short_debt','borrowings_less_cash','borrowings_and_leases_less_cash',
                      'owner_equity','owner_profit','short_debt_if_reclassified','potentially_callable_debt'],
    'regulated_grid_fcff': ['transmission','revenue','opex','accrual_opex_ex_da','cash_tax','cfo_anchor','cash_capex',
                            'historical_cash_after_capex_before_interest','cfo','purchases','cfo_less_purchases',
                            'cash','borrow_short','borrow_long','restricted_cash','outstanding_end','cfo_less_purchases_and_lease_principal','cfo_less_purchases_ex_customer_advance_changes','cfo_less_purchases_ex_three_working_capital_changes','cfo_less_purchases_and_financing_payments','cfo_less_purchases_and_construction_principal','cfo_less_purchases_exploration_and_lease','construction_principal','exploration','purchases'],
    'bank_ri_ddm': ['owner_profit','parent_profit','group_profit','owner_equity','owners_equity','perpetual',
                     'regulatory_total_capital','cbr_bank_n1_0_pct','cbr_group_n20_0_pct','basel_total_capital'],
    'holding_sotp_nav': ['owner_profit','group_profit','owner_equity','associate_impairment','discontinued_profit',
                        'revenue','assets','liabilities','cash','short_debt','long_debt','cfo','cash_purchases'],
}
HASH = re.compile(r'[a-f0-9]{64}')
CASES = ('downside','base','upside')


def model_for(row):
    # Overrides are identity-bound; ticker alone must not determine a model.
    choices = {OVERRIDES[t,row['issuer']] for t in row['tickers'] if (t,row['issuer']) in OVERRIDES}
    if len(choices)>1:raise ValueError('conflicting issuer routes')
    if choices:return next(iter(choices))
    return ROUTES.get(row['route_candidate'],'unclassified')


def dated_source(row, cutoff, base_period=None):
    if (not isinstance(row,dict) or not re.fullmatch(r'https://[^\s]+',row['url']) or
        not HASH.fullmatch(row['sha256']) or not row['locator'].strip()):
        raise ValueError('invalid source metadata')
    anchor=date.fromisoformat(row['date'])
    if not anchor<=date.fromisoformat(row['published'])<=date.fromisoformat(row['seen'])<=cutoff:
        raise ValueError('invalid source chronology')
    if base_period is not None and anchor<base_period:raise ValueError('old source evidence')
    return row


def historical_anchors(row,model):
    """Expose reported values, not normalized forward inputs, preserving units and sources."""
    keys=set(HISTORICAL.get(model,()))
    blocks=[]
    for e in row['evidence']:
        if e['kind'] in ('partial_disclosure','ocr_candidate'):continue
        if e['period']!=row['effective_period']:raise ValueError('wrong historical period')
        if not e.get('source_refs') or not HASH.fullmatch(e['artifact_sha256']):raise ValueError('unbound history')
        for ref in e['source_refs']:
            if not HASH.fullmatch(ref['pdf_sha256']) or not re.fullmatch(r'https://[^\s]+',ref['url']):
                raise ValueError('invalid history source')
        fields={k:v for k,v in e['fields'].items() if k in keys}
        ttm={k:v for k,v in e.get('historical_ttm',{}).items() if k in keys}
        if fields:verify_numeric(fields)
        if ttm:verify_numeric(ttm)
        if fields or ttm:
            blocks.append(dict(module=e['module'],kind=e['kind'],period=e['period'],unit=e['unit'],
                               reported_fields=fields,historical_ttm=ttm,
                               source_refs=e['source_refs'],artifact_sha256=e['artifact_sha256'],
                               limitations=e.get('limitations',[])))
    return blocks


def scope_blockers(row, cutoff):
    scope=row.get('current_reporting_scope',{})
    a=scope.get('assessment') or {}
    period=row.get('effective_period')
    blockers=[]
    # Issuer-reported completed acquisition/issuance confirmed in the exact
    # primary PDF by bank_ownership_events on 26 Dec. A later period alone
    # does not prove a reconciled acquisition or current share denominator.
    if cutoff>=date(2026,12,26) and row['issuer']=='INN:2540283195' and 'T' in row['tickers']:
        blockers.append('post_reporting_acquisition_and_share_issue_requires_pro_forma')
    if any((t,row['issuer']) in PREFERRED_CLASSES for t in row['tickers']):
        blockers.append('held_preferred_share_class_requires_separate_model')
    if len(row['tickers'])!=1:
        blockers.append('multiple_held_share_classes_require_separate_models')
    if not period or not row.get('effective_period_current') or not 0<=(cutoff-date.fromisoformat(period)).days<=210:
        blockers.append('missing_or_stale_current_source')
    if row.get('primary_numeric') is not True: blockers.append('missing_primary_numeric_rows')
    if scope.get('status')!='assessed':blockers.append('scope_audit_unavailable')
    if a.get('basis')!='ifrs_basis_assertion_observed':blockers.append('reporting_basis_or_disclosure_limited')
    if a.get('review') not in ('explicit_unmodified_text','review_text_no_qualification_detected'):
        blockers.append('review_missing_or_qualified')
    if a.get('unconfirmed_ocr_signals'):blockers.append('unresolved_ocr_review')
    if row.get('evidence_tier') in ('historical_qualified','historical_limited_scope','partial_primary'):
        blockers.append('historical_scope_limited')
    if row.get('scope_next_action'):blockers.append(row['scope_next_action'])
    # Absence of a detected qualification is not independent opinion verification.
    return list(dict.fromkeys(blockers))


def validate_packet(row, model, packet, cutoff, ledger_hash, drivers):
    assert_research(packet)
    period=date.fromisoformat(row['effective_period'])
    ref=row['current_reporting_scope']['source_ref']
    expected_scope=[row['issuer'],'IFRS','RUB','million','ordinary']
    if (len(row['tickers'])!=1 or any((t,row['issuer']) in PREFERRED_CLASSES for t in row['tickers'])
        or packet['ordinary_share_ticker']!=row['tickers'][0]
        or packet['issuer']!=row['issuer'] or packet['model']!=model or packet['as_of']!=cutoff.isoformat()
        or packet['period_end']!=row['effective_period'] or packet['ledger_sha256']!=ledger_hash
        or packet['reporting_pdf_sha256']!=ref['pdf_sha256'] or packet['scope']!=expected_scope):
        raise ValueError('packet_identity_period_or_lineage')
    confirmations=set(COMMON_CONFIRMATIONS+CONFIRMATIONS[model])
    if set(packet['confirmations'])!=confirmations:raise ValueError('confirmation set')
    for key in confirmations:
        val=dated_source(packet['confirmations'][key],cutoff,period)
        if val.get('confirmed') is not True or val.get('scope')!=expected_scope:
            raise ValueError('confirmation:'+key)
    if packet['confirmations']['independent_current_report_review']['reporting_pdf_sha256']!=ref['pdf_sha256']:
        raise ValueError('report review lineage')
    if set(packet['forward_driver_sources'])!=set(drivers):
        raise ValueError('missing_sector_driver_sources')
    for key in drivers:
        val=dated_source(packet['forward_driver_sources'][key],cutoff,period)
        if val.get('scope')!=expected_scope:raise ValueError('driver scope:'+key)
    if set(packet['facts'])!=set(FACTS[model]):raise ValueError('missing_or_extra_facts')
    values={}
    for key in FACTS[model]:
        v=dated_source(packet['facts'][key],cutoff,period)
        if (v['scope']!=expected_scope or v['status']!='reviewed_input_not_verified_by_this_tool' or
            date.fromisoformat(v['date'])!=(cutoff if key in ('shares','diluted_shares') else period)):
            raise ValueError('fact scope or status:'+key)
        values[key]=num(v['value'])
        if values[key]<0:raise ValueError('negative fact:'+key)
    if values['shares']<=0 or values['shares']!=values['diluted_shares'] or values['shares']*10**6!=(values['shares']*10**6).to_integral_value():
        raise ValueError('unresolved share basis')
    if model=='bank_ri_ddm' and not (values['common_book']>0 and 0<values['capital_payout_limit']<1):
        raise ValueError('bank common capital basis')
    if set(packet['cases'])!=set(CASES):raise ValueError('complete scenario set required')
    results=[]
    for name in CASES:
        case=packet['cases'][name]
        if case['status']!='explicit_hypothesis_not_forecast' or not case['rationale'].strip():
            raise ValueError('scenario hypothesis and rationale required')
        vals=case['values']
        if set(vals)!=set(HYPOTHESES[model]):raise ValueError('missing scenario inputs')
        results.append(dict(name=name,**scenario(model,values,vals)))
    out_values=[r['conditional_value_per_ordinary_share_rub'] for r in results]
    if out_values!=sorted(out_values):raise ValueError('scenario order inconsistent')
    return results


def scenario(model,facts,raw):
    if model=='holding_sotp_nav':
        if not isinstance(raw['parts'],list) or not raw['parts']:raise ValueError('missing attributable parts')
        parts=[]
        for p in raw['parts']:
            if p.get('basis')!='attributable_equity_nonoverlapping_hypothesis' or not p.get('rationale','').strip():
                raise ValueError('unreconciled segment')
            parts.append(dict(segment_id=p['segment_id'],unit=p['unit'],attributable_equity_value=num(p['value'])))
        equity=sotp_equity(parts,unit='million RUB',unallocated_debt=facts['unallocated_debt'],
                           unallocated_cash=facts['unallocated_cash'],unallocated_claims=facts['unallocated_claims'])
        detail=dict(part_count=len(parts))
    else:
        v={k:num(x) for k,x in raw.items()}
        if model=='bank_ri_ddm':
            if not 0<v['payout']<=facts['capital_payout_limit']:raise ValueError('capital payout cap')
            dividends,explicit,terminal,per_share,final_payout=bank_value(
                facts['common_book']/facts['shares'],v['roe'],v['payout'],v['terminal_roe'],v['growth'],v['cost_of_equity'])
            if final_payout>facts['capital_payout_limit']:raise ValueError('terminal capital payout cap')
            equity=per_share*facts['shares']
            detail=dict(terminal_payout=final_payout,terminal_pv_per_share=terminal)
        else:
            revenue=v['revenue'] if model=='corporate_fcff' else v['tariff_revenue']+v['other_revenue']
            if revenue<=0 or min(v['cash_opex'],v['cash_operating_tax'],v['cash_capex'])<0:
                raise ValueError('invalid operating cash components')
            if model=='regulated_grid_fcff' and (v['tariff_revenue']<=0 or v['other_revenue']<0):
                raise ValueError('invalid grid cash components')
            fcff=revenue-v['cash_opex']-v['cash_operating_tax']-v['delta_working_capital']-v['cash_capex']
            bridge=fcff_equity([fcff],v['wacc'],unit='million RUB',terminal_next=v['terminal_next_fcff'],
                               growth=v['growth'],**{k:facts[k] for k in ('debt','excess_cash','nonoperating_assets','minorities','other_senior_claims')})
            equity=bridge['equity_residual']
            detail=dict(annual_hypothesis_fcff_million_rub=fcff,terminal_pv_million_rub=bridge['terminal_pv'])
    if equity<=0:raise ValueError('nonpositive residual equity')
    return dict(conditional_value_per_ordinary_share_rub=equity/facts['shares'],**detail)


def build(ledger, audit, cutoff, ledger_sha256, audit_sha256, packets=None):
    assert_research(ledger);assert_research(audit)
    if (ledger['as_of']!=cutoff.isoformat() or audit['as_of']!=cutoff.isoformat() or
        ledger['paper_observed_at']!=audit['paper_observed_at'] or
        ledger['reporting_basis_artifact_sha256']!=audit_sha256 or
        ledger['scope_audit_source_sha256']!=audit['ledger_sha256'] or
        ledger['state_sha256']!=audit['state_sha256'] or ledger['coverage_sha256']!=audit['coverage_sha256']):
        raise ValueError('reviewed ledger/audit lineage mismatch')
    rows=ledger['rows']; audits={r['issuer']:r for r in audit['rows']}
    if len(audits)!=len(audit['rows']) or len(rows)!=len({r['issuer'] for r in rows}) or set(audits)!={r['issuer'] for r in rows}:
        raise ValueError('issuer audit universe mismatch')
    tickers=[t for r in rows for t in r['tickers']]
    if any(not r['tickers'] or not re.fullmatch(r'INN:\d{10,12}',r['issuer']) or num(r['gross_mark_rub'])<=0 for r in rows):
        raise ValueError('invalid issuer or gross exposure')
    if len(tickers)!=len(set(tickers)):raise ValueError('duplicate listed share class')
    total=sum((num(r['gross_mark_rub']) for r in rows),D(0))
    if (total!=num(ledger['summary']['gross_mark_rub']) or total<=0 or len(rows)!=ledger['summary']['issuers']
        or sum(r['position_count'] for r in rows)!=ledger['summary']['positions']):
        raise ValueError('gross exposure or position coverage mismatch')
    packets=packets or {}
    if set(packets)-set(audits):raise ValueError('packet issuer not in held universe')
    result=[]
    for row in rows:
        a=audits[row['issuer']]
        scope=row['current_reporting_scope']
        if (row['tickers']!=a['tickers'] or row['effective_period']!=a['period'] or
            row['primary_numeric']!=a['primary_numeric'] or num(row['gross_mark_rub'])!=num(a['gross_mark_rub']) or
            scope['status']!=a['status'] or scope.get('assessment')!=a.get('assessment') or scope.get('source_ref')!=a.get('ref')):
            raise ValueError('issuer audit identity/scope mismatch')
        model=model_for(row);drivers=next((DRIVER_OVERRIDES[t,row['issuer']] for t in row['tickers'] if (t,row['issuer']) in DRIVER_OVERRIDES),row['forward_drivers_required'])
        blockers=scope_blockers(row,cutoff)
        if model=='unclassified':blockers.append('issuer_model_unclassified')
        packet=packets.get(row['issuer'])
        cases=[];status='withheld'
        if packet is None:blockers.append('missing_reviewed_scenario_packet')
        elif not blockers:
            try:
                cases=validate_packet(row,model,packet,cutoff,ledger_sha256,drivers)
                status='conditional_only'
            except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as err:
                blockers.append('packet_invalid:'+str(err)[:160])
        result.append(dict(issuer=row['issuer'],tickers=row['tickers'],name=row['name'],
            sector_candidate=row['route_candidate'],model=model,gross_mark_rub=row['gross_mark_rub'],
            effective_period=row['effective_period'],evidence_tier=row['evidence_tier'],
            historical_anchors=historical_anchors(row,model),ttm_present=row['ttm_present'],
            sector_driver_requirements=drivers,fact_requirements=FACTS.get(model,[]),
            reviewed_confirmation_requirements=COMMON_CONFIRMATIONS+CONFIRMATIONS.get(model,[]),
            hypothesis_requirements=HYPOTHESES.get(model,[]),
            blockers=blockers,status=status,conditional_scenarios=cases,
            verified_fair_value_rub=None,approved=False,eligible=False,valuation_packet_ready=False))
    model_counts=dict(Counter(r['model'] for r in result))
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),
                paper_observed_at=ledger['paper_observed_at'],ledger_sha256=ledger_sha256,
                audit_sha256=audit_sha256,rows=result,
                summary=dict(issuers=len(result),models=model_counts,
                    historical_anchor_issuers=sum(bool(r['historical_anchors']) for r in result),
                    historical_ttm_issuers=sum(r['ttm_present'] for r in result),
                    issuers_with_observed_scope_or_numeric_blocker=sum(bool([b for b in r['blockers'] if b!='missing_reviewed_scenario_packet' and not b.startswith('packet_invalid:')]) for r in result),
                    conditional_issuers=sum(r['status']=='conditional_only' for r in result),verified_valuations=0),
                limitations=['historical fields are not normalized inputs or forecasts',
                   'source metadata and matching hashes do not independently prove their contents',
                   'all numerical scenarios are explicit hypotheses only; not fair prices, ranks, or decisions',
                   'no valuation on qualified or limited current reporting scope',
                   'known preferred or multiple held share classes withheld until separate class-specific model'])


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--ledger',type=Path,required=True);p.add_argument('--audit',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--packets',type=Path)
    p.add_argument('--as-of',type=date.fromisoformat,required=True)
    a=p.parse_args()
    l=a.ledger.read_bytes();s=a.audit.read_bytes()
    packets=json.loads(a.packets.read_bytes()) if a.packets else {}
    r=build(json.loads(l),json.loads(s),a.as_of,sha256(l).hexdigest(),sha256(s).hexdigest(),packets)
    a.output.write_text(json.dumps(r,default=str,ensure_ascii=False,indent=2)+'\n')
    print('HELD VALUATION RESEARCH',r['summary'])

if __name__=='__main__':main()
