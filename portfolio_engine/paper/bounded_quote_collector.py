"""Research-only held-quote collection with monotonic whole-book retries.

The caller supplies a read-only fetch function(endpoint, symbol, timeout_seconds).
No network by default; no order, account, cash or ledger mutation. A real adapter
must honor its deadline and timeouts. Source time is never replaced by receipt time.
"""
from argparse import ArgumentParser
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal as D
import json
from pathlib import Path
from time import monotonic, sleep
from math import isfinite

from .experimental import require_paper
from .quality_report import top_of_book
from ..execution.finam_readonly import _decimal
from .valuation_refresh import quote_row
from .quote_synchronization import (
    audit_archived, stamp, dec, valid_position, quote_state, side_compatible,
    interval, MAX_AGE
)

QUOTE='quotes/latest'
BOOK='orderbook'

def parse(payload, symbol, endpoint):
    if endpoint==QUOTE:
        r=quote_row(payload,symbol)
        # Keep each actual side time if supplied, not inferred.
        q=payload['quote']
        for k in ('bid_time','ask_time'):
            if q.get(k):r[k]=stamp(q[k]).isoformat()
        return r
    if endpoint==BOOK:
        r=top_of_book(payload,symbol)
        r['timestamp_basis']='best_levels_oldest_and_newest_source_times'
        # Use the oldest timestamp of all rows tied at the best level for
        # each side; top_of_book already checked every row and input identity.
        rows=payload['orderbook']['rows']
        for field,price,key in (('buy_size',r['bid'],'bid_time'),('sell_size',r['ask'],'ask_time')):
            r[key]=min(stamp(x['timestamp']) for x in rows if field in x and _decimal(x['price'])==D(price)).isoformat()
        return r
    raise ValueError('unsupported endpoint')

def observation(row,received):
    q=quote_state(row,received)
    flags=q['flags']
    # Preserve structurally valid but stale or wide books as evidence of age.
    # Future, crossed, incomplete or malformed observations never replace them.
    if any(f in flags for f in ('future_timestamp','crossed_book','invalid_timestamp','missing_or_invalid_side')) or 'oldest_at' not in q:
        return None,flags
    return q,flags

def compare(old,new):
    """Both source-time endpoints must be nondecreasing. Never synthesize sides."""
    if old is None:return 'accepted_initial'
    a,b=stamp(old['oldest_at']),stamp(old['newest_at'])
    x,y=stamp(new['oldest_at']),stamp(new['newest_at'])
    if x<a or y<b:return 'rejected_regression'
    # Where both sides are independently known, require each side to be monotonic.
    # Opposite-side time movement can be hidden by identical oldest/newest extrema.
    for k in ('bid_time','ask_time'):
        if k in old and k in new and stamp(new[k])<stamp(old[k]):return 'rejected_side_regression'
    same_price=(dec(old['bid']),dec(old['ask']))==(dec(new['bid']),dec(new['ask']))
    if x==a and not same_price:return 'conflicting_same_oldest'
    if (x,y)==(a,b):
        if not same_price:return 'conflicting_same_oldest'
        # Same economic book; a repeat does not refresh its source timestamp.
        return 'duplicate'
    return 'accepted_newer'

def accept(state,row,received,endpoint):
    q,flags=observation(row,received)
    if q is None:
        return 'rejected_invalid',flags
    for k in ('bid_time','ask_time'):
        if k in row:q[k]=row[k]
    q['endpoint']=endpoint;q['received_at']=received.isoformat()
    old=state.get('selected')
    decision=compare(old,q)
    if decision=='conflicting_same_oldest':
        state['conflict']=True
    elif decision.startswith('accepted'):
        if state.get('conflict') and stamp(q['oldest_at'])<=stamp(old['oldest_at']):
            return 'conflict_not_resolved',flags
        state['selected']=q;state['conflict']=False
    return decision,flags

def assess_selected(state,p,at):
    q=state.get('selected')
    if not q:return 'missing',None
    if state.get('conflict'):return 'same_time_conflict',None
    row=dict(bid=q['bid'],ask=q['ask'],timestamp=q['oldest_at'],newest_timestamp=q['newest_at'],
             timestamp_basis=q['timestamp_basis'])
    for k in ('bid_time','ask_time'):
        if k in q:row[k]=q[k]
    r=quote_state(row,at)
    if not r.get('fresh_two_sided'):return 'stale_or_invalid_at_cutoff',None
    if not side_compatible('',p,r):return 'ledger_regression_or_price_conflict',None
    r['endpoint']=q['endpoint'];r['received_at']=q['received_at']
    if r['valid']:return 'strict_mark',r
    if r['wide_indicative']:return 'wide_indicative',r
    return 'too_wide',None

def collect(paper,fetch,*,max_requests=65,max_retries=20,budget_seconds=90,
            request_timeout=3,pacing_seconds=.32,now=lambda:datetime.now(timezone.utc),
            clock=monotonic,pause=sleep):
    require_paper(paper);observed=stamp(paper['observed_at']);positions=paper['book']['positions']
    if type(max_requests) is not int or not 0<=max_requests<=100 or type(max_retries) is not int or not 0<=max_retries<=20:
        raise ValueError('request cap')
    if not all(isfinite(x) for x in (budget_seconds,request_timeout,pacing_seconds)) or not 0<budget_seconds<=120 or not 0<request_timeout<=5 or not .1<=pacing_seconds<=2:
        raise ValueError('time/pacing cap')
    if now()<observed:raise ValueError('collection before source ledger')
    for t,p in positions.items():valid_position(t,p)
    order=sorted(positions,key=lambda t:(positions[t]['qty']>0,-abs(D(positions[t]['qty'])*dec(positions[t]['mark'])),t))
    states={t:{} for t in order};events=[]
    started=clock();deadline=started+budget_seconds;last_start=None
    def request(t,endpoint,phase):
        nonlocal last_start
        if len(events)>=max_requests:return False
        if last_start is not None:
            wait=max(0,pacing_seconds-(clock()-last_start))
            if clock()+wait>=deadline:return False
            if wait:pause(wait)
        remaining=deadline-clock()
        # A caller that honors the passed timeout may not start beyond budget.
        if remaining<=.01:return False
        last_start=clock();timeout=min(request_timeout,remaining)
        try:
            payload=fetch(endpoint,t+'@MISX',timeout)
            received=now()
            if clock()>deadline:
                decision,flags='discarded_late_response',['deadline_exceeded']
            else:
                row=parse(payload,t+'@MISX',endpoint)
                decision,flags=accept(states[t],row,received,endpoint)
        except Exception as exc:
            received=now();decision,flags='request_or_parse_error',[type(exc).__name__]
        events.append(dict(ticker=t,endpoint=endpoint,phase=phase,decision=decision,flags=flags,
                           received_at=received.isoformat()))
        return True
    for t in order:
        if not request(t,QUOTE,'first'):break
    retries=0
    # Reassess after collection. A retry is targeted only to missing, stale,
    # wide or conflicting held books, never to an unrelated candidate.
    for t in order:
        if retries>=max_retries or len(events)>=max_requests or clock()>=deadline:break
        state=states[t]
        # Do not let a retry cap starve the first attempted read of a holding.
        if not any(e['ticker']==t for e in events):continue
        status,_=assess_selected(state,positions[t],now())
        if status=='strict_mark':continue
        old=state.get('selected')
        endpoint=BOOK
        if old is not None and not state.get('conflict'):
            cap_age=(stamp(old['received_at'])-stamp(old['oldest_at'])).total_seconds()
            # If it was genuinely fresh but aged over the collection window,
            # refresh quotes/latest; stale already at receipt needs orderbook.
            if status=='stale_or_invalid_at_cutoff' and 0<=cap_age<=MAX_AGE:endpoint=QUOTE
        if not request(t,endpoint,'retry'):break
        retries+=1
    cutoff=now()
    strict,wide,missing={},{},{}
    if cutoff<observed:raise ValueError('cutoff before ledger')
    for t,p in positions.items():
        status,q=assess_selected(states[t],p,cutoff)
        if status=='strict_mark':
            strict[t]=dict(price=q['bid'] if p['qty']>0 else q['ask'],at=q['oldest_at'],
                           newest_at=q['newest_at'],source=q['endpoint'],timestamp_basis=q['timestamp_basis'],
                           execution_allowed=False)
        elif status=='wide_indicative':wide[t]=interval(p,q,q['endpoint'])
        else:missing[t]=status
    return dict(research_only=True,trading_enabled=False,execution_allowed=False,
                source_observed_at=paper['observed_at'],cutoff=cutoff.isoformat(),positions=len(positions),
                requests=len(events),retry_requests=retries,request_cap=max_requests,retry_cap=max_retries,
                elapsed_seconds=round(clock()-started,6),budget_seconds=budget_seconds,
                strict_marks=strict,wide_indicative=wide,missing=missing,
                strict_complete=len(strict)==len(positions),full_synchronized_equity=None,
                decisions=dict(Counter(e['decision'] for e in events)),events=events,
                limitations=['only actual whole-book times; no trades or ledger update',
                             'deadline depends on callback honoring timeout; late responses discarded',
                             'source timestamp basis may still lack individual quote side times'])

def archive_retry_report(paper,quotes,quality,max_requests=15):
    """Actual archived first observations; no invented raw retry response."""
    base=audit_archived(paper,quotes,quality,max_requests)
    plan=base['refresh_plan'];items=plan['items'];rows={r['ticker']:r for r in base['rows']}
    repeats=[]
    for item in items:
        t=item['ticker'];r=rows[t];q=r['quote_at_cycle']
        # A repeated identical archive row has no new source observation.
        # This is intentionally a counterfactual, not a live response.
        status='not_replayable_missing_or_invalid'
        if q.get('oldest_at') and q.get('bid') and q.get('ask') and not any(x in q['flags'] for x in ('future_timestamp','crossed_book')):
            status='duplicate_no_source_refresh' if compare(q,q)=='duplicate' else 'conflict'
        repeats.append(dict(ticker=t,endpoint=item['first_read_only_endpoint'],reason=item['reason'],identical_retry_simulation=status))
    return dict(research_only=True,trading_enabled=False,execution_allowed=False,
                source_observed_at=base['source_observed_at'],archive_summary=base['summary'],
                planned_retry_requests=len(items),endpoint_counts=dict(Counter(x['endpoint'] for x in repeats)),
                identical_repeat_simulations=dict(Counter(x['identical_retry_simulation'] for x in repeats)),
                live_retry_requests=0,live_recovered_marks=None,rows=repeats,
                caveat='Historical first observations only; archived retry raw responses unavailable. Repeating the same observation cannot make its source more recent.')

def main():
    p=ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    def read(name):return json.loads((a.root/name).read_text())
    r=archive_retry_report(read('experimental-paper.json'),read('experimental-quotes.json'),read('portfolio-quality.json'))
    a.output.write_text(json.dumps(r,indent=2,ensure_ascii=False)+'\n');print('ARCHIVED QUOTE RETRY',json.dumps(r))
if __name__=='__main__':main()
