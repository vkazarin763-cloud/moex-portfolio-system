import hashlib
import unittest

from portfolio_engine.fundamentals import expectations as e
from portfolio_engine.fundamentals.research_overview import overview


class Preregistration(unittest.TestCase):
    def test_frozen_protocol(self):
        root = e.ROOT / 'ras-forward'
        raw = (root / 'manifest.json').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         '8fadfe0aa9eacab0f90275e500ff4218b4385c0e99ad3821b072f5e0e8b87d8d')
        self.assertEqual(hashlib.sha256((root / 'README.md').read_bytes()).hexdigest(),
                         '19bf97e1e115eb2964cb6a14170f7181c0fa962cbe08c5f1a16406916ab170c3')
        p = e.strict_json(raw)
        self.assertFalse(p['trade_enabled'] or p['entry_eligible'])
        self.assertEqual(len({r['isin'] for r in p['rows']}), 6)
        self.assertEqual({r['target']['ticker'] for r in p['rows'] if r['role']=='paired_panel'},
                         {'MRKV', 'MSNG', 'SVAV', 'SELG'})
        for r in p['rows']:
            self.assertIsNone(r['release_at'])
            self.assertEqual(r['target'], e.target(r['target']['ticker'], 'revenue_growth_yoy', 'group', 'percent'))
            for s in r['sources']:
                self.assertLessEqual(e.parse_clock(s['checked_at']), e.parse_clock(r['known_at']))

    def test_no_live_registration(self):
        self.assertEqual(e.digest(overview()), '4e7ce015237296511280ec8c08685c2cc9caf6c68a2cbbe4fcda0cc6c2382bf2')
