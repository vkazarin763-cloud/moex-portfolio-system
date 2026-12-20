import unittest
from decimal import Decimal as D
from arbitrage.live_basis import PAIRS
from arbitrage.confirmed_replay import economics,parse,replay,target_quotes


def row(t, right="317", pair="ROSN/RNH7"):
    return dict(status="consistent_only",pair=pair,quantity_verified=False,
        exchange_freshness_verified=False,observed_at_ms=t,
        source_book_ms=[1,2],request_intervals_ms=[[t-1000,t],[t-900,t-100]],
        left_bid="314",left_ask="315",right_bid=right,right_ask=str(D(right)+D(1)))


class ReplayTests(unittest.TestCase):
    def test_narrow(self):
        e=economics(PAIRS[3],tuple(map(D,["314","315","317","318"])),
                     tuple(map(D,["315","316","315","316"])),True)
        self.assertEqual(e["gross"],D(100))
        self.assertEqual(e["broker_fee"],D("113.56"))

    def test_widen(self):
        e=economics(PAIRS[3],tuple(map(D,["314","315","310","311"])),
                     tuple(map(D,["314","315","317","318"])),False)
        self.assertEqual(e["gross"],D(500))
        self.assertEqual(e["broker_fee"],D("113.28"))

    def test_old_source_valid_only_as_observation(self):
        self.assertEqual(parse(row(2000))[1],2000)

    def test_invalid_claim(self):
        r=row(2000)
        r["quantity_verified"]=True
        with self.assertRaises(ValueError):
            parse(r)

    def test_target_preserves_width(self):
        self.assertEqual(target_quotes(tuple(map(D,["314","315","317","318"])),D(0)),
                         tuple(map(D,["314","315","314","315"])))

    def test_statistical_round_trip(self):
        rows=[row(2000+i*20000,r) for i,r in enumerate(["317","318","317","316","317","330","315"])]
        r=replay(rows)[0]
        self.assertEqual(r["counts"]["opened"],1)
        self.assertEqual(r["counts"]["closed"],1)
        self.assertGreater(r["statistical_net_before_carry"],0)
        self.assertFalse(r["carry_included"])

    def test_duplicate_rejected(self):
        with self.assertRaises(ValueError):
            replay([row(2000),row(2000)])

    def test_no_future_baseline(self):
        r=replay([row(2000,"317",pair="GAZP/GAZPF")])[0]
        self.assertIsNone(r["best_scenario"])

    def test_gap_does_not_force_exit(self):
        rows=[row(2000+i*20000,r) for i,r in enumerate(["317","318","317","316","317","330"])]
        rows.append(row(300000,"315"))
        r=replay(rows)[0]
        self.assertEqual(r["counts"]["unresolved_gap"],1)
        self.assertEqual(r["statistical_closed"],[])
