import json,unittest
from pathlib import Path
from dataclasses import asdict
from .registry import Hypothesis,register
from .screen import score
from .test_researcher import history
from .triage import controls,verdict

class CompositeTests(unittest.TestCase):
    def test_composite_order_invariance(self):
        p=json.loads(Path(__file__).with_name('batch_20261226.json').read_text())[0]
        q=dict(p,conditions=list(reversed(p['conditions'])))
        self.assertEqual(Hypothesis(**p).id,Hypothesis(**q).id)
        self.assertEqual(len(register([p,q],'2026-12-26T17:10:00Z')),1)
    def test_invalid_boundaries(self):
        p=json.loads(Path(__file__).with_name('batch_20261226.json').read_text())[0]
        for bad in [{"feature":"__import__","op":"gt","threshold":0},{"feature":"gap_bp","op":"eval","threshold":0},{"feature":"gap_bp","op":"gt","threshold":float('nan')}]:
            with self.assertRaises((ValueError,TypeError)):Hypothesis(**dict(p,conditions=[p['conditions'][0],bad]))
    def test_scores_are_causal(self):
        h=Hypothesis('composite',2,0,1,'Rising price and strong close.',conditions=[{'feature':'return_bp','op':'gt','threshold':0},{'feature':'close_location_bp','op':'gt','threshold':5000}],rank_feature='return_bp')
        a=history();self.assertEqual(score(h,a,5),score(h,a[:6],5));self.assertIsNotNone(score(h,a,5))
    def test_legacy_fingerprint_stability(self):
        import hashlib
        p=json.loads(Path(__file__).with_name('seeds.json').read_text())[0]
        rules=dict(p,direction='LONG',timeframe='D1');rules.pop('rationale')
        expected=hashlib.sha256(json.dumps(rules,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        self.assertEqual(Hypothesis(**p).id,expected)
    def test_candidates_never_trade(self):
        m={'trade_count':100,'instrument_count':10,'cagr':0.2,'net_return':0.5,'max_drawdown':-0.1}
        r={'full':[m,m,m],**{str(y):[m,m,m] for y in range(2023,2027)}}
        a=verdict(r,{'equal_weight_buy_hold_return':0.1});self.assertEqual(a['status'],'FORWARD_DATA_COLLECTION_CANDIDATE');self.assertFalse(a['eligible_for_trade'])
        a=verdict(r,{'equal_weight_buy_hold_return':0.7});self.assertEqual(a['status'],'REJECTED_HISTORICAL')
    def test_seeds_are_valid(self):
        p=json.loads(Path(__file__).with_name('batch_20261226.json').read_text())
        self.assertEqual(len(register(p,'2026-12-26T17:10:00Z')),6)
