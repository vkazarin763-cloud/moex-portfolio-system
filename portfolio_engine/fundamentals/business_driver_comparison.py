"""Comparable public metric subset of the frozen business-driver scenario vintage.

Exclude every cash sensitivity proxy and all fair-value/return fields. Reuse
forecast_registry for subsequent exact-scope actual reviews; no historical
hindsight regeneration and no trading.
"""
from datetime import date
from hashlib import sha256
import argparse
import json
from pathlib import Path
from .forecast_registry import forecast_payload

SPECS={
    'PHOR': ('INN:7736216869','2027-12-31','RUB million',
             'consolidated group IFRS; ex operating FX profit = reported operating profit minus signed operating FX',
             {'revenue':'revenue','ex_operating_fx_profit':'ex_operating_fx_profit'}),
    'GCHE': ('INN:7718560636','2027-12-31','RUB million',
             'consolidated group; adjusted EBITDA as defined in issuer release (non-IFRS)',
             {'revenue':'revenue','adjusted_ebitda':'adjusted_ebitda_proxy'}),
    'YDEX': ('INN:3900019850','2027-09-30','RUB billion',
             'consolidated group; adjusted EBITDA as defined in issuer release (non-IFRS)',
             {'revenue':'revenue','adjusted_ebitda':'adjusted_ebitda'}),
}

def records(raw):
    base=json.loads(raw)
    if base['as_of']!='2026-12-26' or base['research_only'] is not True or base['trading_enabled'] is not False:
        raise ValueError('initial source vintage and research guard')
    if base['summary']['scenario_issuers']!=3 or base['summary']['approved_valuations']!=0:
        raise ValueError('incomplete scenario vintage')
    head=sha256(raw).hexdigest()
    result=[]
    if {r['ticker'] for r in base['rows']}!=set(SPECS) or len(base['rows'])!=3:
        raise ValueError('issuer mismatch')
    for row in base['rows']:
        ticker=row['ticker']
        if row['status']!='explicit_hypothesis_not_forecast' or row['approved'] or row['eligible']:
            raise ValueError('status')
        issuer,end,unit,scope,fields=SPECS[ticker]
        scenarios=row['scenarios']
        if isinstance(scenarios,list):scenarios={s['case']:s for s in scenarios}
        if set(scenarios)!={'downside','base','upside'}:raise ValueError('case coverage')
        for case,scenario in scenarios.items():
            vals=scenario['metrics_million_rub'] if ticker=='PHOR' else scenario
            for metric,field in fields.items():
                record=dict(issuer=issuer,ticker=ticker,metric=metric,unit=unit,scope=scope,
                    period_start='2027-01-01',period_end=end,case=case,
                    forecast_as_of=base['as_of'],source_observed_at=base['as_of'],
                    method_id='business_driver_comparison',method_version='v1',predicted=vals[field],
                    source_artifact_sha256=head,status='explicit_hypothesis_not_forecast')
                # Same schema as the existing independent registry.
                forecast_payload(record)
                result.append(record)
    return dict(research_only=True,trading_enabled=False,forecast_records=result,
                source_artifact_sha256=head,as_of=base['as_of'],
                limitations=['only two comparable reported metrics per issuer; same scope and period require primary review',
                             'cash proxies deliberately excluded; no verified prediction or expected stock return'])

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--snapshot',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();res=records(a.snapshot.read_bytes())
    a.output.write_text(json.dumps(res,ensure_ascii=False,indent=2)+'\n')
    print('BUSINESS DRIVER COMPARISON',len(res['forecast_records']),'prospective metric cases; 0 actuals')
if __name__=='__main__':main()
