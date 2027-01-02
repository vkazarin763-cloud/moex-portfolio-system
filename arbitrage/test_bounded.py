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

    def test_archive_restart(self):
        import json,tempfile
        from pathlib import Path
        from unittest.mock import patch
        from arbitrage import depth_reset_shadow_replay as rc
        with tempfile.TemporaryDirectory() as temp, patch.object(rc,"EXPECTED",{"A/B":(2,1)}), patch.object(rc,"ROWS",2):
            d=Path(temp)
            report=dict(run=rc.RUN,trade_enabled=False,strict_rows=2,depth_verified=False,
                        units={"A/B":100},sizes={"A@RTSX":100,"B@RTSX":10},
                        pairs={"A/B":["A@RTSX","B@RTSX"]},
                        models={"A/B":{"counts":{"thin":2,"samples":2,"reset":1}}})
            (d/"report.json").write_text(json.dumps(report))
            f=d/"strict.jsonl"
            f.write_text("".join(json.dumps(dict(row(10000+i*1000,depth=1),pair="A/B",epoch=[i,1,1]))+"\n" for i in range(2)))
            result=rc.replay(d)
            self.assertEqual(result,rc.replay(d))
            self.assertEqual(result["pairs"]["A/B"]["reset_priority_gap_book_pair"]["pair_reset"],1)
            self.assertEqual(result["executable"],0)
            f.write_bytes(f.read_bytes()[:-1])
            with self.assertRaises(ValueError): rc.replay(d)

    def test_retry_after_rows(self):
        from arbitrage.continuous import retry_delay
        self.assertEqual(retry_delay(17,{"http_retry_floor_seconds":120},2),120)
        self.assertEqual(retry_delay(17,{},32),2)
