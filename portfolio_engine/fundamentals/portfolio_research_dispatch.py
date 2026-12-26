"""Research dispatcher over the current reviewed paper portfolio, not a trade signal.

Routes all held issuer identities through sector-specific diagnostics, schedules
a bounded number of evidence-review tasks, and retains unresolved tasks across
cycles. Scores are operational work priority, never an investment ranking.
"""
import argparse
from collections import Counter
from datetime import date, datetime
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo
from .held_thesis_audit import guard, number, observations, timestamp
from .held_thesis_change_monitor import hashed, observation_map, scope_extract
from .held_valuation_research import model_for
from .held_fundamental_coverage import ROUTE_BY_KEY

VERSION=1
DAILY_LIMIT=5
COOLDOWN_DAYS=7
INDIVIDUAL={
    ('MRKU','INN:6671163413'):'grid_regional_tariff_history',
    ('MRKP','INN:5260200603'):'grid_regional_tariff_history',
    ('PHOR','INN:7736216869'):'phosagro_business_drivers',
    ('GCHE','INN:7718560636'):'cherkizovo_business_drivers',
    ('YDEX','INN:3900019850'):'yandex_business_drivers',
}
FINANCIAL={'bank_or_bank_group','financial_or_holding'}
COMPARATIVE_OPERATING=('revenue','operating_profit','owner_profit','group_profit','parent_profit','cfo')
COMPARATIVE_FINANCIAL=('owner_profit','group_profit','parent_profit','owner_equity','net_interest')
WAIT_SCOPE={'verify_auditor_qualification_and_perimeter','review_missing_or_qualified','historical_scope_limited','reporting_basis_or_disclosure_limited'}
STRUCTURAL={'post_reporting_acquisition_and_share_issue_requires_pro_forma','held_preferred_share_class_requires_separate_model',
            'multiple_held_share_classes_require_separate_models','verify_auditor_qualification_and_perimeter',
            'sector_metric_mismatch','sector_cash_definition_needs_review','review_missing_or_qualified',
            'historical_scope_limited','reporting_basis_or_disclosure_limited'}

def digest(raw):return sha256(raw).hexdigest()
def load(path):
    raw=path.read_bytes();return json.loads(raw),digest(raw)
def unique(rows,key):
    d={r[key]:r for r in rows}
    if len(d)!=len(rows):raise ValueError('duplicate '+key)
    return d

def same_statement_cues(row,thesis):
    """Report-based comparisons; not normalized economic or risk changes."""
    scope=row.get('current_reporting_scope') or {};a=scope.get('assessment') or {}
    if (row['primary_numeric'] is not True or row['effective_period_current'] is not True or
        scope.get('status')!='assessed' or a.get('basis')!='ifrs_basis_assertion_observed' or
        a.get('review') not in ('explicit_unmodified_text','review_text_no_qualification_detected') or
        a.get('unconfirmed_ocr_signals')):
        return []
    metrics=COMPARATIVE_FINANCIAL if row['route_candidate'] in FINANCIAL else COMPARATIVE_OPERATING+('borrowings_less_cash','cash_after_reported_purchases_proxy')
    hits={}
    for o in thesis['historical_observations']:
        if o['window']!='latest_period' or o['period_end']!=row['effective_period']:continue
        for key,pair in o['metrics'].items():
            if key not in metrics or len(pair)!=2 or None in pair:continue
            now,prior=map(number,pair)
            # No percentage for zero/negative base except a sign crossing.
            code=None
            if key=='borrowings_less_cash':
                if prior>0 and now>=prior*D('1.2'):code='reported_debt_proxy_up_20pct'
                elif prior<=0<now:code='reported_debt_proxy_crossed_positive'
            elif prior>0 and now<0:code='reported_positive_to_negative'
            elif prior>0 and now<=prior*D('.8'):code='reported_decline_20pct'
            elif prior<=0<now:code='reported_negative_or_zero_to_positive'
            hits.setdefault(key,[]).append(dict(metric=key,period=o['period_end'],unit=o['unit'],module=o['module'],
                    current=str(now),prior=str(prior),cue=code,source_refs=o['source_refs'],proxy_construction=o.get('proxy_construction') if key=='cash_after_reported_purchases_proxy' else None))
    # If two reviewed modules disagree, report a comparison-definition issue,
    # never choose the more alarming number or aggregate units.
    result=[]
    for key,rows in sorted(hits.items()):
        variants={(r['unit'],r['current'],r['prior'],r['proxy_construction']) for r in rows}
        if not any(r['cue'] for r in rows):continue
        if len(variants)>1:
            result.append(dict(metric=key,cue='parallel_definitions_require_reconciliation',observations=rows))
        else:
            result.append(rows[0])
    return result

def validate_inputs(ledger,lh,thesis,th,valuation,vh,monitor):
    for obj in (ledger,thesis,valuation,monitor):guard(obj)
    for obj in (thesis,valuation):
        if (obj['as_of'],obj['paper_observed_at'])!=(ledger['as_of'],ledger['paper_observed_at']):raise ValueError('date/snapshot binding')
    if thesis['input_sha256']['reviewed_ledger']!=lh or valuation['ledger_sha256']!=lh:raise ValueError('ledger binding')
    snapshot=monitor['snapshot']
    if (monitor['snapshot_sha256']!=hashed(snapshot) or snapshot['input_sha256']['ledger']!=lh or
        snapshot['input_sha256']['thesis']!=th or snapshot['paper_observed_at']!=ledger['paper_observed_at'] or
        snapshot['as_of']!=ledger['as_of']):raise ValueError('monitor binding')
    L=unique(ledger['rows'],'issuer');V=unique(valuation['rows'],'issuer');T=unique(thesis['rows'],'ticker');C=unique(monitor['changes'],'ticker')
    if set(L)!=set(V) or set(T)!=set(C) or set(T)!=set(snapshot['rows']):raise ValueError('issuer/ticker population mismatch')
    if len(L)!=ledger['summary']['issuers'] or sum(len(r['tickers']) for r in L.values())!=len(T):raise ValueError('position count mismatch')
    total=sum(number(r['gross_mark_rub']) for r in L.values())
    if not total>0 or total!=number(ledger['summary']['gross_mark_rub']):raise ValueError('gross coverage')
    for issuer,r in L.items():
        v=V[issuer]
        for x in (r,v):
            if any(x.get(k) is not False for k in ('approved','eligible','valuation_packet_ready')):raise ValueError('approval')
        if r['tickers']!=v['tickers'] or r['effective_period']!=v['effective_period'] or v['model']!=model_for(r) or number(v['gross_mark_rub'])!=number(r['gross_mark_rub']):raise ValueError('valuation identity')
        if sum(number(T[t]['gross_mark_rub']) for t in r['tickers'])!=number(r['gross_mark_rub']):raise ValueError('ticker gross mismatch')
        for t in r['tickers']:
            tt=T[t];cc=C[t];snap=snapshot['rows'][t]
            if any(x['issuer']!=issuer for x in (tt,cc,snap)) or tt['current_period']!=r['effective_period'] or tt['current_reporting_scope']!=r['current_reporting_scope']:raise ValueError('issuer scope')
            if any(tt.get(k) is not False for k in ('approved','eligible','execution_allowed','valuation_packet_ready')) or cc['execution_allowed'] is not False or cc['thesis_invalidated'] is not False:raise ValueError('nonresearch thesis')
            if snap['metrics']!=observation_map(tt,r) or snap['scope']!=scope_extract(r) or snap['flags']!=sorted(set(tt['quality_flags'])):raise ValueError('monitor observation mismatch')
            if r['route_candidate']!=ROUTE_BY_KEY.get((t,issuer)) and r['route_candidate'] is not None:raise ValueError('route identity mismatch')
    return L,V,T,C,total

def proof_profiles(grid,business,day):
    result={}
    if grid is not None:
        guard(grid)
        if grid['as_of']!=day or grid['summary']['verified_2027_tariff_books']!=0 or grid['summary']['approved_valuations']!=0:raise ValueError('grid vintage/approval')
        for r in grid['rows']:
            if r['status']=='historical_regulatory_components_only' and r['verified_2027_tariff'] is False:
                result[r['ticker']]='historical_grid_book_verified'
    if business is not None:
        guard(business)
        if not date.fromisoformat(business['as_of'])<=date.fromisoformat(day)<date(2027,1,1) or business['summary']['approved_valuations']!=0:raise ValueError('business vintage/approval')
        for r in business['rows']:
            if r['status']=='explicit_hypothesis_not_forecast' and r['approved'] is False and r['eligible'] is False:result[r['ticker']]='conditional_business_scenarios_available'
    return result

def build(ledger,lh,thesis,th,valuation,vh,monitor,*,grid=None,business=None,previous=None,review_day=None):
    L,V,T,C,total=validate_inputs(ledger,lh,thesis,th,valuation,vh,monitor)
    cutoff=review_day or date.fromisoformat(ledger['as_of'])
    if not 0<=(cutoff-date.fromisoformat(ledger['as_of'])).days<=7:raise ValueError('review predates data or snapshot too old')
    day=cutoff.isoformat();profiles=proof_profiles(grid,business,day)
    top={x['issuer'] for x in sorted(L.values(),key=lambda x:(-number(x['gross_mark_rub']),x['issuer']))[:5]}
    old={};count=0
    if previous is not None:
        guard(previous)
        if previous.get('version')!=VERSION or previous.get('state_sha256')!=hashed(previous['state']):raise ValueError('previous queue integrity')
        state=previous['state']
        if date.fromisoformat(state['as_of'])>cutoff or timestamp(state['paper_observed_at'])>timestamp(ledger['paper_observed_at']):raise ValueError('older snapshot')
        old=state['tasks'];count=state['daily_dispatched'] if state['as_of']==day else 0
        if type(count) is not int or not 0<=count<=DAILY_LIMIT:raise ValueError('dispatch budget')
    rows=[];tasks={}
    for issuer,r in sorted(L.items()):
        v=V[issuer];ts=[T[t] for t in r['tickers']];cs=[C[t] for t in r['tickers']]
        flags=sorted({x for t in ts for x in t['quality_flags']});blockers=sorted(set(v['blockers']))
        structural=sorted(set(flags+blockers)&STRUCTURAL)
        cues=same_statement_cues(r,ts[0]);negative_cues=[x for x in cues if x['cue']!='reported_negative_or_zero_to_positive']
        # One work item per issuer, not one per ticker or headline.
        new_fin=sorted({x['status'] for c in cs for x in c['financial_changes']})
        news=sorted({hashed([e['identity'],key,e.get('current'),e.get('status')]) for c in cs for key in ('newly_observed_leads','revised_leads','explicitly_deleted_leads','integrity_issues') for e in c['news_changes'][key]})
        individual=next((INDIVIDUAL[t,issuer] for t in r['tickers'] if (t,issuer) in INDIVIDUAL),None)
        profile=next((profiles[t] for t in r['tickers'] if t in profiles),None)
        source_basis=dict(period=r['effective_period'],scope=scope_extract(r),primary_numeric=r['primary_numeric'],current=r['effective_period_current'],
                          route=r['route_candidate'],blockers=blockers,flags=flags,
                          observations=[{k:v for k,v in x.items() if k!='artifact_sha256'} for x in observations(r)])
        signature=hashed(source_basis)
        lifecycle=hashed(sorted(t['original_fill_id'] for t in ts))
        last=old.get(issuer)
        if last is not None and last['lifecycle']==lifecycle and last['source_signature']==signature:
            new_fin=sorted(set(new_fin)|set(last['pending_financial_changes']))
            news=sorted(set(news)|set(last['pending_news_leads']))[:64]
        source_missing=not (r['effective_period_current'] and r['primary_numeric'])
        # Known redacted statements and already-modeled qualified scopes need
        # new primary evidence, not repeated parsing of the same source.
        no_new_information=not (new_fin or news or negative_cues)
        known_redacted=(issuer=='INN:8602067092' and 'UPRO' in r['tickers'] and source_missing)
        modeled_scope_wait=(individual and (profile or (r['effective_period'] and r['effective_period']<='2026-09-30'))
                            and structural and set(structural)<=WAIT_SCOPE)
        waiting=bool(no_new_information and (known_redacted or modeled_scope_wait))
        if waiting:priority=6;action='wait_for_new_primary_or_regulatory_disclosure'
        elif source_missing:priority=0;action='recover_or_reconcile_primary_report'
        elif structural:priority=1;action='resolve_scope_share_class_or_structural_event'
        elif negative_cues:priority=2;action='review_reported_comparative_change'
        elif new_fin:priority=2;action='review_changed_source_or_reporting_scope'
        elif news:priority=3;action='verify_headline_leads_against_primary_disclosure'
        elif issuer in top and not individual:priority=4;action='develop_individual_business_driver_model'
        elif individual and not profile:priority=4;action='refresh_individual_profile_evidence'
        else:priority=5;action='complete_sector_driver_evidence'
        fingerprint=hashed(dict(source_signature=signature,lifecycle=lifecycle,action=action,news=news,financial_changes=new_fin))
        previous_same=bool(last and last['fingerprint']==fingerprint)
        dispatched=last.get('last_dispatched_day') if previous_same else None
        eligible_for_review=not waiting and (not dispatched or (cutoff-date.fromisoformat(dispatched)).days>=COOLDOWN_DAYS)
        item=dict(issuer=issuer,tickers=r['tickers'],sector_candidate=r['route_candidate'],valuation_research_model=v['model'],
                  individual_profile=individual,profile_status=profile or ('profile_evidence_not_supplied' if individual else 'sector_template_only'),
                  gross_mark_rub=r['gross_mark_rub'],gross_weight_pct=str((number(r['gross_mark_rub'])*100/total).quantize(D('.001'))),
                  top_five_by_paper_gross=issuer in top,priority=priority,action=action,source_period=r['effective_period'],
                  primary_numeric=r['primary_numeric'],scope_status=(r['current_reporting_scope'] or {}).get('status'),
                  reported_comparative_cues=cues,structural_review_flags=structural,
                  new_or_pending_financial_changes=new_fin,new_or_pending_headline_id_count=len(news),
                  sector_driver_requirements=v['sector_driver_requirements'],reviewed_confirmation_requirements=v['reviewed_confirmation_requirements'],
                  review_fingerprint=fingerprint,same_pending_work=previous_same,last_dispatched_day=dispatched,
                  eligible_for_research_dispatch=eligible_for_review,dispatch_status='waiting_for_source' if waiting else 'pending_cooldown' if not eligible_for_review else 'queued',
                  approved=False,eligible=False,execution_allowed=False,verified_fair_value_rub=None)
        rows.append(item)
        tasks[issuer]=dict(lifecycle=lifecycle,source_signature=signature,fingerprint=fingerprint,pending_financial_changes=new_fin,pending_news_leads=news,last_dispatched_day=dispatched)
    # Bounded by work urgency, then exposure of existing *paper* book. Stable
    # ordering, oldest dispatch first on ties; not a buy/sell or return score.
    ready=sorted((r for r in rows if r['eligible_for_research_dispatch']),key=lambda r:(r['last_dispatched_day'] is not None,r['priority'],r['last_dispatched_day'] or '',-number(r['gross_mark_rub']),r['issuer']))
    selected=ready[:max(0,DAILY_LIMIT-count)]
    for i,r in enumerate(selected,1):
        r.update(dispatch_status='selected_for_research',dispatch_sequence=count+i,last_dispatched_day=day)
        tasks[r['issuer']]['last_dispatched_day']=day
    state=dict(as_of=day,paper_observed_at=ledger['paper_observed_at'],daily_dispatched=count+len(selected),tasks=tasks)
    return dict(research_only=True,trading_enabled=False,version=VERSION,as_of=day,evidence_as_of=ledger['as_of'],paper_observed_at=ledger['paper_observed_at'],
                input_sha256=dict(ledger=lh,thesis=th,valuation=vh,monitor_snapshot=monitor['snapshot_sha256']),
                daily_budget=DAILY_LIMIT,cooldown_days=COOLDOWN_DAYS,state=state,state_sha256=hashed(state),
                rows=sorted(rows,key=lambda x:(x['priority'],-number(x['gross_mark_rub']),x['issuer'])),
                selected_issuer_ids=[r['issuer'] for r in selected],
                summary=dict(issuers=len(rows),routed=sum(x['sector_candidate'] is not None for x in rows),individual_profile_count=sum(x['individual_profile'] is not None for x in rows),
                             individual_evidence_available=sum(x['profile_status'] in ('historical_grid_book_verified','conditional_business_scenarios_available') for x in rows),
                             comparative_cue_issuers=sum(bool(x['reported_comparative_cues']) for x in rows),selected=len(selected),
                             dispatched_today=state['daily_dispatched'],pending=len(rows)-len(selected),waiting_for_new_disclosure=sum(x['dispatch_status']=='waiting_for_source' for x in rows),actions=dict(Counter(x['action'] for x in rows)),verified_valuations=0),
                limitations=['operational work priority only, no signals or orders; selected is not completed',
                 'reported same-statement pairs are comparison cues, not independently normalized changes; source changes and headline matches are not verified economic events',
                 'sector profile and individual evidence are diagnostic only; unresolved work persists until evidence signature changes or cooldown permits another review',
                 'already modeled or explicitly redacted scopes wait for a new primary source unless a new review cue appears',
                 'no trade execution, no real account access, no API or LLM usage in this dispatcher'])

def main():
    p=argparse.ArgumentParser()
    for k in ('ledger','thesis','valuation','monitor','output'):p.add_argument('--'+k,type=Path,required=True)
    for k in ('grid','business','previous'):p.add_argument('--'+k,type=Path)
    p.add_argument('--review-day',type=date.fromisoformat)
    a=p.parse_args()
    l,lh=load(a.ledger);t,th=load(a.thesis);v,vh=load(a.valuation);m,_=load(a.monitor)
    if a.output.resolve() in {x.resolve() for x in (a.ledger,a.thesis,a.valuation,a.monitor,a.grid,a.business,a.previous) if x}:raise ValueError('output cannot replace inputs')
    kwargs={k:load(getattr(a,k))[0] for k in ('grid','business','previous') if getattr(a,k)}
    r=build(l,lh,t,th,v,vh,m,review_day=a.review_day,**kwargs)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print('PORTFOLIO RESEARCH DISPATCH',r['summary'],'selected',r['selected_issuer_ids'])
if __name__=='__main__':main()
