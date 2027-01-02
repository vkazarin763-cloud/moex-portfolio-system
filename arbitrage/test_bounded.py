import unittest
from decimal import Decimal as D
from arbitrage.test_streaming_paper import row, baseline
from arbitrage.depth_reset_shadow_replay import ContractHypothesis, stress
from arbitrage.streaming_paper import StreamingModel


class Bounds(unittest.TestCase):
    def test_subsecond(self):
        for t in (10500,10400):
            m=StreamingModel(100)
            m.feed(row(10000))
            m.feed(row(10500))
            with self.assertRaises(ValueError): m.feed(row(t))

    def test_invalid(self):
        for k,v in [('depth',[-1]*4),('depth',[True]*4),('epoch',[1]),('left_bid','101'),
                    ('source_book_ms',[7000,7000]),('source_book_ms',[10001]*2)]:
            with self.assertRaises(ValueError): StreamingModel(100).feed(dict(row(10000),**{k:v}))

    def test_unequal(self):
        m=ContractHypothesis(100,[10,100])
        for i,d in enumerate(([10,10,1,1],[9,10,1,1],[10,10,0,1])):
            m.feed(dict(row(10000+i*1000),depth=d))
        self.assertEqual(m.stats['thin'],2)

    def test_gap_halt(self):
        m=StreamingModel(100)
        for r in baseline()+[row(22000,5),row(23000,5),row(31000),row(32000)]: m.feed(r)
        self.assertTrue(m.halted)
        self.assertEqual(m.tickets[0]['state'],'unresolved')
        self.assertFalse(StreamingModel(100).history)

    def test_stress(self):
        t=dict(state='closed',contracts=[10,1],units=100,net_after_orphan_stress=D(80))
        self.assertEqual(stress(t,D(1),D(2),D('.01')),13)
        with self.assertRaises(ValueError): stress(t,None,D(1),D(0))
