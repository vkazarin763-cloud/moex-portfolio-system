"""Read-only held-market snapshot audit. No broker requests or execution.

Distinguish source age at collection, elapsed collection time, and spread.
A wide fresh two-sided quote can supply an explicitly indicative interval,
never a fill, synchronized strict mark, or a substitute for missing quotes.
"""
from argparse import ArgumentParser
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import re

from .experimental import require_paper
from .quality_report import top_of_book
from .valuation_refresh import quote_row

MAX_AGE = 120
STRICT_SPREAD = D('0.005')
INDICATIVE_SPREAD_CAP = D('0.05')  # research availability limit, NOT the fill policy


def stamp(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.tzinfo is None:raise ValueError('missing source timezone')
    return t


def dec(value):
    x=D(str(value))
    if not x.is_finite():raise ValueError('nonfinite')
    return x


def valid_position(t,p):
    if (not re.fullmatch(r'[A-Za-z0-9_.-]{1,32}',t) or type(p['qty']) is not int or
        p['qty']==0 or dec(p['mark'])<=0):
        raise ValueError('invalid position identity or quantity')
    stamp(p['mark_at'])


def quote_state(row, at):
    """Assess price and timestamps without receipt-time substitution."""
    if row.get('error'):return dict(valid=False,flags=['quote_error:'+str(row['error'])[:80]])
    flags=[]
    try:
        # Legacy archive has the quote timestamp only; raw payload parser preserves
        # any side timestamps. Use oldest for age, newest for future-time rejection.
        times=[stamp(row['timestamp'])]
        for key in ('newest_timestamp','bid_time','ask_time'):
            if row.get(key):times.append(stamp(row[key]))
        lo,hi=min(times),max(times)
        age=(at-lo).total_seconds()
        if hi>at:flags.append('future_timestamp')
        elif age>MAX_AGE:flags.append('stale_timestamp')
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return dict(valid=False,flags=['invalid_timestamp'])
    try:
        bid,ask=dec(row['bid']),dec(row['ask'])
        if min(bid,ask)<=0:raise ValueError('nonpositive')
    except (ValueError,TypeError,KeyError,ArithmeticError):
        return dict(valid=False,flags=flags+['missing_or_invalid_side'],age_seconds=age)
    spread=(ask/bid-1)
    if ask<bid:flags.append('crossed_book')
    elif spread>STRICT_SPREAD:flags.append('spread_above_0.5pct')
    fresh=not any(f in flags for f in ('future_timestamp','stale_timestamp','crossed_book'))
    return dict(valid=fresh and spread<=STRICT_SPREAD,fresh_two_sided=fresh,
                wide_indicative=fresh and STRICT_SPREAD<spread<=INDICATIVE_SPREAD_CAP,
                flags=flags or ['valid'],age_seconds=age,
                oldest_at=lo.isoformat(),newest_at=hi.isoformat(),
                timestamp_basis=row.get('timestamp_basis','quote_timestamp_only_side_times_not_archived'),
                bid=str(bid),ask=str(ask),spread_pct=str(spread*100))


def side_compatible(t, p, assessed):
    """Do not regress a book mark or reprice an equal source timestamp."""
    price=dec(assessed['bid'] if p['qty']>0 else assessed['ask'])
    old=stamp(p['mark_at']);new=stamp(assessed['oldest_at'])
    return new>old or (new==old and price==dec(p['mark']))


def interval(p,q,source):
    """Signed-position interval; adverse side only as an indicative liquidation mark."""
    bid,ask=dec(q['bid']),dec(q['ask'])
    qty=D(p['qty'])
    lo,hi=sorted((qty*bid,qty*ask))
    return dict(status='wide_spread_indicative_only',execution_allowed=False,
                strict_synchronized_mark=False,source=source,at=q['oldest_at'],
                newest_at=q['newest_at'],timestamp_basis=q['timestamp_basis'],
                bid=str(bid),ask=str(ask),spread_pct=q['spread_pct'],
                adverse_reference_price=str(bid if qty>0 else ask),
                signed_mark_interval_rub=[str(lo),str(hi)],qty=p['qty'])


def plan(rows, max_requests=15):
    if type(max_requests) is not int or not 0<=max_requests<=20:raise ValueError('refresh request cap')
    missing=[r for r in rows if not r['strict_quote_at_cycle']]
    def priority(r):
        repair={'missing':0,'additional_indicative_interval_only':1}.get(r['quality_overlay_status'],2)
        return (r['qty']>0,repair,-dec(r['gross_model_mark_rub']),r['ticker'])
    missing.sort(key=priority)
    result=[]
    for r in missing[:max_requests]:
        cause=r['noneligible_cause']
        endpoint='quotes/latest' if cause=='aged_out_during_collection' else 'orderbook'
        result.append(dict(ticker=r['ticker'],symbol=r['ticker']+'@MISX',
                           first_read_only_endpoint=endpoint,
                           reason=cause,execution_allowed=False,
                           prior_overlay_result=r['quality_overlay_status']))
    return dict(status='plan_only_no_requests',max_requests=max_requests,
                planned_first_reads=len(result),items=result,remaining_unplanned=len(missing)-len(result),
                policy=['holdings_only_short_first_then_missing_and_wide_marks_then_gross_exposure','use actual bid/ask source timestamps',
                        'for source-already-stale, prefer orderbook instead of repeated last-quote reads',
                        'do not relax execution spread/age; never restamp from HTTP receipt',
                        're-evaluate every accepted mark at one final cutoff; unresolved coverage remains missing'])


def audit_archived(paper,quotes,quality,max_requests=15):
    require_paper(paper);require_paper(quotes);require_paper(quality)
    p_at=stamp(paper['observed_at']);v=quality['valuation'];v_at=stamp(v['at'])
    if stamp(quality['source_observed_at'])!=p_at or v_at<p_at or v.get('execution_allowed') is not False:
        raise ValueError('archive snapshot mismatch')
    book=paper['book'];positions=book['positions'];marks=v['marks'];missing=v['missing']
    if (len(missing)!=len(set(missing)) or set(marks)&set(missing) or set(marks)|set(missing)!=set(positions) or
        v['count']!=len(marks) or v['total']!=len(positions) or v['complete']!=(not missing)):
        raise ValueError('quality overlay universe mismatch')
    if dec(quality['model_equity'])!=dec(book['equity']):raise ValueError('model equity mismatch')
    stale=book.get('stale_marks',[])
    if len(stale)!=len(set(stale)) or set(stale)!={t for t,p in positions.items() if p.get('mark_fresh') is not True}:
        raise ValueError('stale marks mismatch')
    result=[];qualified_overlay={};wide={}
    for t,p in sorted(positions.items()):
        valid_position(t,p)
        row=quotes['quotes'].get(t,{})
        qcycle=quote_state(row,p_at);qnow=quote_state(row,v_at)
        try:
            age_capture=dec(row['age_seconds'])
            capture=stamp(row['timestamp'])+timedelta(seconds=float(age_capture))
            if capture>p_at+timedelta(milliseconds=5):raise ValueError('capture after snapshot')
            capture_at=capture.isoformat()
        except (ValueError,TypeError,KeyError,ArithmeticError,OverflowError):
            age_capture=None;capture_at=None
        strict=qcycle['valid'] and (age_capture is None or age_capture>=0) and side_compatible(t,p,qcycle)
        cause=None
        if not strict:
            if age_capture is not None and age_capture<0:
                cause='source_future_at_capture'
            elif age_capture is not None and age_capture>MAX_AGE:
                cause='source_already_stale_at_capture'
            elif 'stale_timestamp' in qcycle['flags'] and age_capture is not None and 0<=age_capture<=MAX_AGE:
                cause='aged_out_during_collection'
            elif qcycle.get('fresh_two_sided') and 'spread_above_0.5pct' in qcycle['flags']:
                cause='fresh_but_wide_spread'
            elif qcycle['valid']:
                cause='regressive_or_conflicting_quote'
            else:cause=qcycle['flags'][0]
        if strict and p.get('mark_quality')=='execution_fresh':
            # Existing mark and source side should agree for archived quote replay.
            if stamp(p['mark_at'])!=stamp(qcycle['oldest_at']) or dec(p['mark'])!=dec(qcycle['bid'] if p['qty']>0 else qcycle['ask']):
                raise ValueError('archived strict mark mismatch:'+t)
        status='missing'
        if t in marks:
            a=marks[t];mt=stamp(a['at']);price=dec(a['price'])
            if not 0<price or not 0<=(v_at-mt).total_seconds()<=MAX_AGE:
                raise ValueError('stale archived quality mark:'+t)
            if mt<stamp(p['mark_at']) or (mt==stamp(p['mark_at']) and price!=dec(p['mark'])):
                raise ValueError('regressive archived quality mark:'+t)
            if a['source']=='finam_quote':
                if (not qnow['valid'] or mt!=stamp(qnow['oldest_at']) or
                    price!=dec(qnow['bid'] if p['qty']>0 else qnow['ask'])):
                    raise ValueError('ordinary quote overlay mismatch:'+t)
                status='archive_quote_replayed_timestamp_only'
            elif a['source']=='finam_orderbook':
                # Quality artifact retains accepted price/oldest timestamp, not raw
                # best levels or newest timestamp: never claim independent raw verification.
                status='archive_orderbook_accepted_raw_sides_unavailable'
            else:raise ValueError('unknown quality mark source')
            qualified_overlay[t]=dict(status=status,price=str(price),at=mt.isoformat(),source=a['source'],execution_allowed=False)
        elif qnow.get('wide_indicative') and (age_capture is None or age_capture>=0) and side_compatible(t,p,qnow):
            wide[t]=interval(p,qnow,'archived_finam_quote')
            status='additional_indicative_interval_only'
        result.append(dict(ticker=t,qty=p['qty'],gross_model_mark_rub=str(abs(p['qty'])*dec(p['mark'])),
            model_mark_quality=p.get('mark_quality'),model_mark_at=p['mark_at'],
            capture_age_seconds=str(age_capture) if age_capture is not None else None,
            capture_at_derived_not_source_time=capture_at,reported_at_capture_fresh=row.get('fresh_two_sided_at_capture'),
            quote_at_cycle=qcycle,quote_at_quality_cutoff=qnow,
            strict_quote_at_cycle=bool(strict),noneligible_cause=cause,quality_overlay_status=status))
    if v['complete'] and v.get('equity') is not None:
        rebuilt=dec(book['cash'])+sum((D(positions[t]['qty'])*dec(m['price']) for t,m in marks.items()),D(0))
        if dec(v['equity'])!=rebuilt:raise ValueError('quality equity conflict')
    if not v['complete'] and v.get('equity') is not None:raise ValueError('partial equity supplied')
    strict_count=sum(r['strict_quote_at_cycle'] for r in result)
    oldest=min((stamp(x['at']) for x in qualified_overlay.values()),default=None)
    newest=max((stamp(x['at']) for x in qualified_overlay.values()),default=None)
    remaining=sorted(set(positions)-set(qualified_overlay)-set(wide))
    return dict(research_only=True,trading_enabled=False,execution_allowed=False,
                source_observed_at=paper['observed_at'],quality_cutoff=v['at'],
                summary=dict(positions=len(positions),strict_quote_at_cycle=strict_count,
                    model_mark_quality=dict(Counter(r['model_mark_quality'] for r in result)),
                    noneligible_causes=dict(Counter(r['noneligible_cause'] for r in result if r['noneligible_cause'])),
                    archive_quality_accepted=len(qualified_overlay),
                    archive_quote_replayed=sum(x['source']=='finam_quote' for x in qualified_overlay.values()),
                    archive_orderbook_accepted_not_raw_reverified=sum(x['source']=='finam_orderbook' for x in qualified_overlay.values()),
                    archive_overlay_oldest_timestamp_span_seconds=(newest-oldest).total_seconds() if oldest else None,
                    extra_wide_indicative_intervals=len(wide),indicative_coverage_including_archive=len(qualified_overlay)+len(wide),
                    archive_quality_policy_complete=bool(v['complete']),independent_full_sync_verified=False,unresolved_after_indicative=remaining),
                rows=result,archived_quality_marks=qualified_overlay,wide_intervals=wide,
                full_synchronized_equity=None,refresh_plan=plan(result,max_requests),
                limitations=['historical quote timestamp only, side timestamps not stored',
                             'archived orderbook acceptance is not independently revalidated without raw levels',
                             'wide fresh interval is not a strict synchronized mark or executable quote',
                             'no complete NAV is recomputed from these marks; original ledger remains unchanged',
                             'no network, broker calls, positions or strategy changes'])


def assess_raw_snapshot(paper, quote_payloads, orderbook_payloads, cutoff):
    """Pure helper for a *separate* fresh raw snapshot, validating source identity/timestamps.

    Caller must archive the actual full REST payload. Does not call the REST API.
    Quote and orderbook cannot be mixed into synthesized bid/ask.
    """
    require_paper(paper)
    if cutoff.tzinfo is None or cutoff<stamp(paper['observed_at']):raise ValueError('snapshot cutoff')
    positions=paper['book']['positions']
    if (set(quote_payloads)|set(orderbook_payloads))-set(positions):raise ValueError('nonheld payload')
    strict,wide,missing={},{},{}
    for t,p in sorted(positions.items()):
        valid_position(t,p);symbol=t+'@MISX';candidates=[];errors=[]
        for source,payloads,parse in (('finam_quote',quote_payloads,quote_row),
                                      ('finam_orderbook',orderbook_payloads,top_of_book)):
            if t not in payloads:continue
            try:
                raw=parse(payloads[t],symbol)
                if source=='finam_orderbook':raw['timestamp_basis']='best_levels_oldest_and_newest_source_times'
                q=quote_state(raw,cutoff)
                if q.get('fresh_two_sided') and side_compatible(t,p,q):
                    candidates.append((source,q))
                else:errors.append([source,q['flags'] if not q['valid'] else ['regressive_or_conflicting_quote']])
            except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,IndexError) as err:
                errors.append([source,type(err).__name__])
        # Freshest independently valid whole book wins; never join two sources.
        candidates.sort(key=lambda x:stamp(x[1]['oldest_at']),reverse=True)
        same_time_conflict=any(stamp(q['oldest_at'])==stamp(other['oldest_at']) and
             (dec(q['bid']),dec(q['ask']))!=(dec(other['bid']),dec(other['ask'])) for i,(source,q) in enumerate(candidates)
             for _,other in candidates[i+1:])
        if same_time_conflict:
            missing[t]=[['sources','conflicting_same_time_quotes']];continue
        # If freshest is wide, don't mask it with an older narrow quote.
        if candidates:
            source,q=candidates[0]
            if q['valid']:
                strict[t]=dict(price=q['bid'] if p['qty']>0 else q['ask'],source=source,
                    at=q['oldest_at'],newest_at=q['newest_at'],timestamp_basis=q['timestamp_basis'],execution_allowed=False,
                    bid=q['bid'],ask=q['ask'],spread_pct=q['spread_pct'])
            elif q['wide_indicative']:wide[t]=interval(p,q,source)
            else:missing[t]=[[source,'fresh_spread_above_indicative_cap']]
        else:missing[t]=errors
    independent_side_times=sum(r['timestamp_basis'] in ('both_quote_sides','best_levels_oldest_and_newest_source_times') for r in strict.values())
    return dict(research_only=True,trading_enabled=False,execution_allowed=False,source_observed_at=paper['observed_at'],
        cutoff=cutoff.isoformat(),strict_valuation_marks=strict,wide_indicative_intervals=wide,
        missing=missing,strict_complete=len(strict)==len(positions),
        independently_timestamped_strict_marks=independent_side_times,
        full_two_sided_timestamp_coverage=independent_side_times==len(positions),
        full_synchronized_equity=None,limitations=['read-only snapshot; original ledger untouched',
        'if normal quote lacks both side timestamps, source timestamp remains only documented basis',
        'wide spread is not a strict synchronized or executable mark'])


def main():
    parser=ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--root',type=Path,help='directory of three archived readiness JSON files')
    source.add_argument('--raw-snapshot',type=Path,help='separate research-only full quote and orderbook payloads with observed_at cutoff')
    parser.add_argument('--paper',type=Path,help='unchanged experimental paper artifact, required with raw-snapshot')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--max-requests',type=int,default=15)
    a=parser.parse_args()
    if a.raw_snapshot:
        if not a.paper:parser.error('--paper required with --raw-snapshot')
        names=['experimental-paper.json','raw-snapshot.json'];paths=[a.paper,a.raw_snapshot]
    else:
        if a.paper:parser.error('--paper only allowed with --raw-snapshot')
        names=['experimental-paper.json','experimental-quotes.json','portfolio-quality.json'];paths=[a.root/n for n in names]
    if a.output.resolve() in {p.resolve() for p in paths}:raise ValueError('cannot overwrite source artifacts')
    data=[p.read_bytes() for p in paths]
    if a.raw_snapshot:
        paper,raw=map(json.loads,data);require_paper(raw)
        result=assess_raw_snapshot(paper,raw['quotes'],raw['orderbooks'],stamp(raw['observed_at']))
    else:
        result=audit_archived(*(json.loads(x) for x in data),max_requests=a.max_requests)
    result['input_sha256']={name:sha256(raw).hexdigest() for name,raw in zip(names,data)}
    a.output.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)+'\n')
    if a.raw_snapshot:
        print('RAW SNAPSHOT',len(result['strict_valuation_marks']),'strict marks,',
              result['independently_timestamped_strict_marks'],'both-side timestamps; missing',list(result['missing']))
    else:
        print('QUOTE SYNCHRONIZATION',result['summary'])
        print('QUOTE RETRY PLAN',[(x['ticker'],x['first_read_only_endpoint']) for x in result['refresh_plan']['items']])
if __name__=='__main__':main()
