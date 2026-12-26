"""Measure identical read-only annual cash bridge passes in one isolated runner."""
from argparse import ArgumentParser
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from .annual_cash_bridges import CATALOG, report
from ..cashflows.raw_source_cache import summarize as raw_stats
from ..cashflows.ocr_page_cache import summarize as ocr_stats

def benchmark(state,cutoff,data):
    specs=json.loads(CATALOG.read_text())
    expected=len(specs);unique=len({s['raw_sha256'] for s in specs})
    variables=('PORTFOLIO_SHARED_RAW_CACHE','PORTFOLIO_RAW_CACHE_LOG','PORTFOLIO_OCR_CACHE','PORTFOLIO_OCR_CACHE_LOG')
    previous={k:os.environ.get(k) for k in variables}
    phases=[]
    try:
        with TemporaryDirectory() as td:
            root=Path(td)
            os.environ['PORTFOLIO_SHARED_RAW_CACHE']=str(root/'raw')
            os.environ['PORTFOLIO_OCR_CACHE']=str(root/'tsv')
            for phase in ('cold','warm'):
                rl=root/(phase+'-raw.jsonl');ol=root/(phase+'-ocr.jsonl')
                os.environ['PORTFOLIO_RAW_CACHE_LOG']=str(rl)
                os.environ['PORTFOLIO_OCR_CACHE_LOG']=str(ol)
                start=perf_counter()
                result=report(state,cutoff,data,cache=root/(phase+'-legacy'))
                elapsed=perf_counter()-start
                if len(result['documents'])!=expected or any(x['status']!='historical_primary_rows' for x in result['documents']) or any(x['status']!='historical_cash_bridge_only' for x in result['issuers']):
                    raise ValueError('incomplete bridge benchmark')
                if result['verified_valuations'] or result['trading_enabled'] or not result['research_only']:
                    raise ValueError('unexpected benchmark scope')
                digest=sha256(json.dumps(result,default=str,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
                phases.append(dict(phase=phase,wall_seconds=round(elapsed,6),documents=expected,issuer_pairs=len(result['issuers']),result_sha256=digest,raw=raw_stats(rl),ocr=ocr_stats(ol)))
    finally:
        for k,v in previous.items():
            if v is None:os.environ.pop(k,None)
            else:os.environ[k]=v
    a,b=phases
    if a['result_sha256']!=b['result_sha256']:raise ValueError('cold/warm output mismatch')
    for p in phases:
        raw=p['raw'];ocr=p['ocr']
        if raw['requests']!=expected or raw['failed_requests'] or raw['cache_write_failures'] or ocr['failed'] or ocr['write_failures']:
            raise ValueError('benchmark failure or unexpected request count')
    if a['raw']['verified_network_fetches']!=unique or b['raw']['verified_network_fetches']!=0 or b['raw']['shared_hits']!=expected:
        raise ValueError('unexpected cold/warm network counts')
    if a['ocr']['computed']<=0 or b['ocr']['computed']!=0 or b['ocr']['hit']!=a['ocr']['requests']:
        raise ValueError('unexpected cold/warm full page OCR counts')
    return dict(research_only=True,trading_enabled=False,phases=phases,
                speed_ratio=round(a['wall_seconds']/b['wall_seconds'],3),
                elapsed_reduction_seconds=round(a['wall_seconds']-b['wall_seconds'],6),
                caveat='Whole annual cash bridge diagnostic only, excludes all other workflows. Header/crop OCR and all validation still run. One measured pair, not a future SLA.')

def main():
    p=ArgumentParser(description=__doc__)
    for k in ('state','data','output'):p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--as-of',type=date.fromisoformat,required=True)
    a=p.parse_args();r=benchmark(json.loads(a.state.read_text()),a.as_of,a.data)
    a.output.write_text(json.dumps(r,indent=2)+'\n');print('ANNUAL REPORT COLD WARM',json.dumps(r))
if __name__=='__main__':main()
