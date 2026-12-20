import unittest
from arbitrage.forward import permission_check
from arbitrage.forward_paper import simulate, evaluate, summary


def row(i, price=102):
    t = 100000 + i*1000
    return dict(observed_at_ms=t, source_book_ms=[t-1,t], epoch=[0,0,0],
                status="strict_source_filter", quantity_verified=False,
                exchange_freshness_verified=False, depth=[100]*4,
                left_bid="100", left_ask="100.01", right_bid=str(price),
                right_ask=str(price+.01))


def sample():
    return [row(i,102+i%2) for i in range(10)] + [row(10,110), row(11,110),
                                                 row(12,101), row(13,101)]


class Forward(unittest.TestCase):
    def test_confirm_both_legs_later(self):
        ticket, = simulate(sample(), 100)["tickets"]
        self.assertEqual((ticket["opened_ms"],ticket["closed_ms"]), (111000,113000))
        self.assertEqual(ticket["state"], "closed")
        self.assertGreater(ticket["net_before_carry"], 0)

    def test_orphan_stress(self):
        ticket, = simulate(sample(), 100)["tickets"]
        self.assertLess(ticket["net_after_orphan_stress"], ticket["net_before_carry"])
        self.assertGreater(ticket["orphan_unwind_scenario"], 1)

    def test_lost_depth(self):
        rows = sample()
        rows[11]["depth"][2] = 99
        self.assertFalse(simulate(rows, 100)["tickets"])

    def test_move(self):
        rows = sample()
        rows[11] = row(11,109)
        self.assertFalse(simulate(rows, 100)["tickets"])

    def test_delayed_exit(self):
        rows = sample()
        rows[13] = row(16)
        self.assertEqual(simulate(rows,100)["tickets"][0]["state"], "unresolved")

    def test_reset(self):
        rows = sample()
        rows[12]["epoch"][0] += 1
        self.assertEqual(simulate(rows,100)["tickets"][0]["reason"], "gap")

    def test_stale(self):
        rows = sample()
        rows[11]["source_book_ms"] = [100000]*2
        with self.assertRaises(ValueError):
            simulate(rows,100)

    def test_contradictory_time(self):
        with self.assertRaises(ValueError):
            simulate([row(1),row(1)],100)

    def test_degraded(self):
        report = evaluate(dict(status="degraded",run="test"),sample())
        self.assertFalse(report["models"])
        self.assertIn("закрыто 0",summary(report))

    def test_permissions(self):
        data = dict(symbol="S", trade_lot_size="1", is_tradable=True,
                    longable=dict(value="AVAILABLE"),shortable=dict(value="AVAILABLE"))
        self.assertEqual(permission_check("S",data),"both_sides_reported")
        data["shortable"]["value"] = "HTB"
        self.assertEqual(permission_check("S",data),"restricted")
        data["is_tradable"] = False
        self.assertEqual(permission_check("S",data),"blocked")
