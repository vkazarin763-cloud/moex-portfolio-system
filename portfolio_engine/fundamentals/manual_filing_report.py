"""Read-only financial evidence report; never modifies verified research or the paper ledger."""
import argparse
import json
from collections import Counter, defaultdict
from calendar import monthrange
from datetime import date
from decimal import Decimal
from pathlib import Path
import re

DEFAULT_EVIDENCE = Path(__file__).with_name('manual_cashflow_evidence_2026_12_25.json')


def require_paper(obj):
    if obj.get('research_only') is not True or obj.get('trading_enabled') is not False:
        raise ValueError('not an isolated research input')


def review(state, evidence, paper, today):
    require_paper(evidence)
    require_paper(paper)
    records = state['progress']
    if any(r.get('approved') is not False or r.get('eligible') is not False for r in records.values()):
        raise ValueError('unexpected approved archive')
    axes = Counter(k for r in records.values() for k in r.get('observations', {}))
    by_issuer = defaultdict(list)
    for key, r in records.items():
        by_issuer[r.get('issuer')].append((key, r))
    checked = defaultdict(dict)
    invalid = []
    for row in evidence['rows']:
        key = row['key']
        src = records.get(key, {})
        try:
            if any(row.get(k) is not False for k in ('approved','eligible','perimeter_verified')):
                raise ValueError('approval flag')
            if any(row[k] != src[k] for k in ('issuer','ticker','year','months','pdf_sha256')):
                raise ValueError('record revision')
            if row['source'] != src['source'] or not all(re.fullmatch('[a-f0-9]{64}', h) for h in (row['source']['sha256'],row['pdf_sha256'])):
                raise ValueError('source revision')
            if row['standard'] != 'IFRS' or row['currency'] != 'RUB' or row['scale'] != 3 or row['months'] not in (3,6,9,12):
                raise ValueError('unsupported units')
            if date.fromisoformat(evidence['review_date']) > today or date.fromisoformat(row['source']['retrieved_at'][:10]) > today:
                raise ValueError('future evidence')
            if row['review_method'] not in ('text_reconciled','visual_page_review') or type(row['comparative_reclassified']) is not bool:
                raise ValueError('review metadata')
            fields = row['fields']
            for k in ('cfo','signed_purchases'):
                v = fields[k]
                if any(type(v[x]) is not int for x in ('page','value','prior')) or v['page'] <= 0:
                    raise ValueError('invalid observations')
            a, b = fields['cfo']['value'], fields['cfo']['prior']
            c, d = -fields['signed_purchases']['value'], -fields['signed_purchases']['prior']
            if min(c,d) < 0: raise ValueError('purchase sign')
            # Refuse conflicting manual/archive values; absence is not zero.
            obs = src.get('observations', {})
            for metric, val, prior in [('cfo',a,b),('combined',-c,-d),('cash_capex',c,d)]:
                if metric in obs:
                    o=obs[metric]
                    if (o['value'],o['scale'],o['currency'])!=(val,3,'RUB') or ('prior' in o and o['prior']!=prior):
                        raise ValueError('archived value conflict')
            ident=(row['year'],row['months'])
            if ident in checked[row['issuer']]:
                checked[row['issuer']][ident]=None
                raise ValueError('duplicate period')
            checked[row['issuer']][ident]=dict(key=key,ticker=row['ticker'],source=row['source'],pdf_sha256=row['pdf_sha256'],
                cfo=a,prior_cfo=b,cash_capex=c,prior_cash_capex=d,fcf_proxy=a-c,prior_fcf_proxy=b-d,
                cfo_page=fields['cfo']['page'],capex_page=fields['signed_purchases']['page'],
                year=row['year'],months=row['months'],comparative_reclassified=row['comparative_reclassified'],
                review_method=row['review_method'],approved=False,eligible=False)
        except (ValueError,KeyError,TypeError) as exc:
            invalid.append(dict(key=key,reason=str(exc)))
    items=[]
    for issuer, periods in sorted(checked.items()):
        valid=[v for v in periods.values() if v is not None]
        if not valid: continue
        recent=max(valid,key=lambda v:(v['year'],v['months']))
        annual=periods.get((recent['year']-1,12)) if recent['months']!=12 else None
        ttm=None
        if annual:
            cfo=annual['cfo']+recent['cfo']-recent['prior_cfo']
            capex=annual['cash_capex']+recent['cash_capex']-recent['prior_cash_capex']
            if capex >= 0:
                ttm=dict(cfo=cfo,cash_capex=capex,fcf_proxy=cfo-capex,inputs=[annual['key'],recent['key']],
                    approved=False,eligible=False,provisional=True,
                    limitations=['perimeter_not_independently_verified','publication_date_unverified','reviewer_independence_pending']+
                    (['comparative_reclassification_requires_reconciliation'] if recent['comparative_reclassified'] or annual['comparative_reclassified'] else []))
        items.append(dict(issuer=issuer,ticker=recent['ticker'],latest=recent,documents=sorted(valid,key=lambda v:(v['year'],v['months'])),
                          provisional_ttm=ttm,approved=False,eligible=False))
    # Rank by gross modeled exposure, not predicted direction. Group share classes by issuer.
    holdings=defaultdict(lambda: {'tickers': [], 'gross': Decimal(0)})
    for ticker, p in paper['book']['positions'].items():
        issuer=p.get('issuer') or 'unmapped:'+ticker
        qty, mark=Decimal(str(p['qty'])),Decimal(str(p['mark']))
        if not qty.is_finite() or not mark.is_finite() or not qty or mark<=0:raise ValueError('invalid position')
        holdings[issuer]['tickers'].append(ticker)
        holdings[issuer]['gross'] += abs(qty)*mark
    queue=[]
    manual={i['issuer']:i for i in items}
    for issuer,p in sorted(holdings.items(),key=lambda x:(-x[1]['gross'],x[0])):
        docs=[(k,r) for k,r in by_issuer.get(issuer, []) if type(r.get('year')) is int and r.get('months') in (3,6,9,12)]
        latest=max(((r['year'],r['months']) for _,r in docs),default=None)
        candidates=[(k,r) for k,r in docs if (r['year'],r['months'])==latest]
        age=(today-date(latest[0],latest[1],monthrange(*latest)[1])).days if latest else None
        fresh=age is not None and 0<=age<=210
        flags=sorted({i for _,r in candidates for i in r.get('issues',[])})
        has_pair=any({'cfo','cash_capex'}<=r.get('observations',{}).keys() for _,r in candidates)
        reviewed=manual.get(issuer,{}).get('latest',{})
        is_current=bool(reviewed and (reviewed['year'],reviewed['months'])==latest)
        action=('find_primary_filing' if not candidates else 'find_newer_primary_filing' if not fresh else
                'independent_scope_and_publication_review' if is_current or (has_pair and not flags) else
                'reconcile_archive_issues' if has_pair else 'review_latest_primary_pages')
        queue.append(dict(issuer=issuer,tickers=sorted(p['tickers']),gross_mark=str(p['gross']),latest_period=latest,period_age_days=age,
                          candidate_keys=[k for k,_ in candidates],archive_issues=flags,latest_archive_cash_pair=has_pair,
                          manual_latest_cash_pair=is_current,action=action,
                          eligible=False))
    return dict(research_only=True,trading_enabled=False,as_of=today.isoformat(),units='thousand RUB for reviewed statements; not market quotes',
                archive_counts=dict(documents=len(records),issuer_count=len(by_issuer),cfo=axes['cfo'],explicit_capex_row=axes['capex'],
                derived_cash_capex=axes['cash_capex'],fcf_proxy=axes['fcf_proxy']),verified_approval_count=0,
                manually_checked_reports=sum(len(x['documents']) for x in items),reviewed_issuers=items,invalid_review_rows=invalid,held_review_queue=queue)


def main():
    p=argparse.ArgumentParser()
    for k in ('state','paper','output'): p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--evidence',type=Path,default=DEFAULT_EVIDENCE)
    a=p.parse_args()
    result=review(json.loads(a.state.read_text()),json.loads(a.evidence.read_text()),json.loads(a.paper.read_text()),date.today())
    a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print('MANUAL CASHFLOW REVIEW',result['archive_counts'],result['manually_checked_reports'],len(result['held_review_queue']),len(result['invalid_review_rows']))


if __name__=='__main__':main()
