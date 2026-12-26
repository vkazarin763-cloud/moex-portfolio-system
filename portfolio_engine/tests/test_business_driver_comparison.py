import json
import unittest
from datetime import date
from pathlib import Path
from portfolio_engine.fundamentals import business_driver_scenarios as b
from portfolio_engine.fundamentals import business_driver_comparison as c
from portfolio_engine.fundamentals.forecast_registry import append_registry, evaluate

class BusinessDriverComparison(unittest.TestCase):
    def raw(self):
        return json.dumps(b.build(date(2026,12,26)),ensure_ascii=False,indent=2).encode()
    def test_only_comparable_metrics_and_horizons(self):
        raw=self.raw(); r=c.records(raw)
        self.assertEqual(len(r['forecast_records']),18)
        self.assertEqual({x['metric'] for x in r['forecast_records']},{'revenue','adjusted_ebitda','ex_operating_fx_profit'})
        self.assertEqual({x['period_end'] for x in r['forecast_records'] if x['ticker']=='YDEX'},{'2027-09-30'})
        self.assertEqual({x['period_end'] for x in r['forecast_records'] if x['ticker']!='YDEX'},{'2027-12-31'})
        for x in r['forecast_records']:
            self.assertEqual(x['source_artifact_sha256'],r['source_artifact_sha256'])
        registry=append_registry(None,forecast=json.dumps(r).encode(),recorded_at='2026-12-26T04:00:00+00:00',illustrative=True,source_artifacts=[raw])
        self.assertEqual(len(registry['events']),18)
        self.assertEqual(evaluate(registry,as_of='2026-12-26T04:00:00+00:00')['pending_horizon_count'],18)
    def test_no_hindsight_or_trade(self):
        data=json.loads(self.raw()); data['as_of']='2027-01-01'
        with self.assertRaises(ValueError):c.records(json.dumps(data).encode())
        data['as_of']='2026-12-26'; data['trading_enabled']=True
        with self.assertRaises(ValueError):c.records(json.dumps(data).encode())
