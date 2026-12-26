"""Run frozen historical triage with an audited legacy MOEX session loader."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from .registry import Hypothesis,register
from .screen import Bar,evaluate
from .triage import controls,verdict


def main():
    p=argparse.ArgumentParser(); p.add_argument('--legacy-checkout',type=Path,required=True)
    p.add_argument('--archive-sha256',required=True); p.add_argument('--registered-at',required=True)
    p.add_argument('--proposals',type=Path,default=Path(__file__).with_name('seeds.json'))
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    if len(args.archive_sha256)!=64 or any(c not in '0123456789abcdef' for c in args.archive_sha256): raise ValueError('archive hash required')
    root=args.legacy_checkout.resolve(); sys.path.insert(0,str(root))
    from scripts.daily_strategy_discovery import load_universe
    dates,old,audit=load_universe(root/'reports/multi_timeframe_candles',root/'reports/moex_stock_calendar.json')
    panel={s:[Bar(x['date'],x['open'],x['high'],x['low'],x['close'],x['volume']) for x in item['rows']] for s,item in old.items()}
    # All historical intervals have been seen by prior research; no holdout claim.
    # Fixed year partitions reset to cash; pre-period history only for signals.
    records=register(json.loads(args.proposals.read_text()),args.registered_at)
    periods=[('full','2023-01-01','2026-12-03')]+[(str(y),f'{y}-01-01',f'{y}-12-31') for y in range(2023,2027)]
    report={'research_only':True,'trade_enabled':False,'archive_sha256':args.archive_sha256,'audit':audit,
            'data_limitations':['calendar fallback in legacy archive','unverified split/dividend adjustments','survivorship bias','historic sample already observed','hypothetical fills, no market impact or lot rounding'],
            'cost_note':'15, 30 and 60 bp per side are stress assumptions, not broker tariff', 'runs':[], 'controls':{k:controls(panel,s,e,30) for k,s,e in periods}}
    for r in records:
        h=Hypothesis(**r['rules']); r['status']='HISTORICAL_DIAGNOSTIC_ONLY'
        r['results']={k:[evaluate(h,panel,s,e,c) for c in (15,30,60)] for k,s,e in periods}
        r['triage']=verdict(r['results'],report['controls']['full'])
        report['runs'].append(r)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x') as out: json.dump(report,out,indent=2,ensure_ascii=False,allow_nan=False)

if __name__=='__main__': main()
