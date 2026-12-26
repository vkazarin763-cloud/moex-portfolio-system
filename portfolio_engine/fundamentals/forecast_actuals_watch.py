"""Read-only annual source queue for the prospective 2027–29 research vintage.

A filing link or parsed archive candidate alone never permits performance
scoring. Exact reviewed actual rows must be passed to forecast_registry.
"""
from datetime import date
import argparse
import json
from pathlib import Path
import re
from .portfolio_forward_scenarios import IDENTITIES

HEX=re.compile(r'[a-f0-9]{64}')

def watch(state,cutoff):
    rows=[]
    for ticker,issuer in sorted(IDENTITIES.items()):
        for year in (2027,2028,2029):
            end=date(year,12,31)
            row=dict(issuer=issuer,ticker=ticker,year=year,period_end=end.isoformat(),status='pending_horizon',
                     candidates=[],approved=False,eligible=False,actual_verified=False)
            if cutoff>end:
                row['status']='pending_primary_annual'
                for k,v in state['progress'].items():
                    if (v.get('issuer'),v.get('ticker'),v.get('year'),v.get('months'))!=(issuer,ticker,year,12):continue
                    src=v.get('source') or {}
                    try:
                        when=date.fromisoformat(src['retrieved_at'][:10])
                        ok=(end<when<=cutoff and v.get('approved') is False and v.get('eligible') is False and
                            HEX.fullmatch(src['sha256']) and HEX.fullmatch(v['pdf_sha256']) and
                            re.fullmatch(r'https://[^\s]+',src['url']))
                    except (ValueError,TypeError,KeyError):ok=False
                    if not ok:continue
                    row['candidates'].append(dict(key=k,url=src['url'],raw_sha256=src['sha256'],pdf_sha256=v['pdf_sha256'],
                        retrieved_at=src['retrieved_at'],identity_candidate=v.get('identity_candidate'),
                        ifrs_indicator=v.get('ifrs_indicator'),issues=v.get('issues',[]),requires_review=True))
                if row['candidates']: row['status']='source_candidate_requires_independent_review'
            rows.append(row)
    return dict(research_only=True,trading_enabled=False,as_of=cutoff.isoformat(),rows=rows,
                summary=dict(issuer_years=len(rows),pending_horizon=sum(r['status']=='pending_horizon' for r in rows),
                             missing_closed_year_sources=sum(r['status']=='pending_primary_annual' for r in rows),
                             candidates_for_review=sum(r['status']=='source_candidate_requires_independent_review' for r in rows),
                             independently_verified_actuals=0),
                limitations=['only checks existing public financial archive; does not discover unarchived documents',
                    'period, reporting perimeter, actual row, units and publication must be independently reviewed before scoring',
                    'never modifies forecast registry, portfolio, strategy or positions'])

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--state',type=Path,required=True);p.add_argument('--as-of',type=date.fromisoformat,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();r=watch(json.loads(a.state.read_bytes()),a.as_of)
    a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')
    print('FORECAST ACTUALS WATCH',r['summary'])

if __name__=='__main__':main()
