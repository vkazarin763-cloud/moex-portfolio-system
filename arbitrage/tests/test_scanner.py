import unittest
from dataclasses import replace
from decimal import Decimal as D
from arbitrage.pricing import Book, Fee, Instrument, LegCosts
from arbitrage.cash_carry import DatedPair, CarryCosts
from arbitrage.calendar_spread import CalendarPair
from arbitrage.statistical import OnlineSpread
from arbitrage.scanner import scenario_task, statistical_task, scan


class ScannerTests(unittest.TestCase):
    def setUp(self):
        self.s = Instrument("S", "RUB", 1, D("1"), D("1"))
        self.f = Instrument("F", "RUB", 10, D("1"), D("1"))
        self.g = Instrument("G", "RUB", 10, D("1"), D("1"))
        self.books = {"S": Book("S", D("99"), D("100"), 50, 50, 1000),
                      "F": Book("F", D("1050"), D("1060"), 5, 5, 1000),
                      "G": Book("G", D("1100"), D("1110"), 5, 5, 1000)}
        self.fee = LegCosts(Fee(D("0"), D("0")), Fee(D("0"), D("0")))
        self.carry = CarryCosts(D("0"), D("0"), D("0"), D("0"))
        self.common = dict(max_age_ms=100, max_skew_ms=10, max_bundles=1)
        self.dated = scenario_task("dated", "dated", ("S","F"),
            args=(DatedPair(self.s,self.f,100000),),
            assumptions=dict(self.common, direction="cash_and_carry",
                             settlement_stock=D("120"), settlement_future_basis=D("0"),
                             stock_costs=self.fee, future_costs=self.fee, carry=self.carry),
            units_verified=True, costs_verified=True)

    def run_scan(self, tasks, **kwargs):
        return scan(tasks, self.books, **(dict(now_ms=1010,min_net_cash=D("0")) | kwargs))

    def test_all_four_strategies(self):
        perpetual = scenario_task("perp", "perpetual", ("S","F"),
            args=(self.s,self.f), assumptions=dict(self.common,
                direction="long_stock_short_future", holding_ms=1000,
                exit_stock_value=D("120"), exit_future_basis=D("0"),
                funding_receipt_per_bundle=D("0"), stock_costs=self.fee,
                future_costs=self.fee, carry=self.carry),
            units_verified=True,costs_verified=True)
        calendar = scenario_task("cal", "calendar", ("F","G"),
            args=(CalendarPair("S",self.f,self.g,100000,200000),),
            assumptions=dict(self.common,direction="long_near_short_far",holding_ms=1000,
                exit_near_value=D("120"), exit_far_spread=D("0"),
                near_costs=self.fee,far_costs=self.fee,
                financing_per_bundle=D("0"),reserve_per_bundle=D("0")),
            units_verified=True,costs_verified=True)
        engine = OnlineSpread(self.s,self.f,window=5,min_samples=3,
            sample_interval_ms=1000,max_gap_ms=5000,max_age_ms=100,max_skew_ms=10,
            entry_z=D("2"),min_std=D(".01"),min_net_cash=D("1"))
        stat = statistical_task("stat",engine,narrowing_cost=D("2"),widening_cost=D("2"),
            units_verified=True,costs_verified=True)
        rows=self.run_scan([self.dated,perpetual,calendar,stat])
        self.assertEqual([x.status for x in rows],["scenario_candidate"]*3+["observing"])
        self.assertEqual([x.net_cash for x in rows[:3]],[D("50"),D("50"),D("40")])
        self.assertEqual(rows[3].reason,"warmup")

    def test_unverified_units_blocked(self):
        row=self.run_scan([replace(self.dated,units_verified=False)])[0]
        self.assertEqual(row.reason,"unverified_units_or_costs")

    def test_unverified_costs_blocked(self):
        self.assertEqual(self.run_scan([replace(self.dated,costs_verified=False)])[0].status,"blocked")

    def test_missing_book(self):
        del self.books["F"]
        self.assertEqual(self.run_scan([self.dated])[0].reason,"missing_book")

    def test_stale_data(self):
        self.assertEqual(self.run_scan([self.dated],now_ms=2000)[0].status,"blocked")

    def test_threshold(self):
        self.assertEqual(self.run_scan([self.dated],min_net_cash=D("50"))[0].status,"rejected")

    def test_duplicate_task(self):
        with self.assertRaises(ValueError):
            self.run_scan([self.dated,self.dated])

    def test_invalid_book_does_not_block_other_task(self):
        bad=replace(self.dated,name="bad",symbols=("S","UNKNOWN"))
        self.assertEqual([r.status for r in self.run_scan([bad,self.dated])],
                         ["blocked","scenario_candidate"])

    def test_locked_book(self):
        self.books["S"]=replace(self.books["S"],bid=D("100"))
        self.assertEqual(self.run_scan([self.dated])[0].reason,"locked_or_crossed_book")
