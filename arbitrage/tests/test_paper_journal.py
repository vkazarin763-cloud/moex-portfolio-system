import tempfile
import unittest
from pathlib import Path
from decimal import Decimal as D
from sqlite3 import IntegrityError
from arbitrage.pricing import Instrument, Book, Fee, LegCosts
from arbitrage.paper_journal import PaperJournal


class PaperJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/"paper.sqlite"
        self.j = PaperJournal(self.path)
        self.long = Instrument("STOCK", "RUB", 10, D("10"), D("10"))
        self.short = Instrument("FUTURE", "RUB", 100, D("1"), D("1"))
        self.costs = LegCosts(Fee(D("0"), D("1")), Fee(D("0"), D("2")))
        self.args = dict(long_costs=self.costs, short_costs=self.costs,
            bundles=1, reserve_cash=D("5"), units_verified=True, costs_verified=True,
            now_ms=1000, max_age_ms=100, max_skew_ms=100)
        self.exit_args = dict(carry_cash=D("10"), now_ms=2000,
            max_age_ms=100, max_skew_ms=100, reason="target")

    def tearDown(self):
        self.j.close()
        self.temp.cleanup()

    def entry(self, depth=10):
        return Book("STOCK", D("99"), D("100"), depth, depth, 990), Book(
            "FUTURE", D("10500"), D("10501"), 1, 1, 995)

    def exit(self, depth=10):
        return Book("STOCK", D("101"), D("102"), depth, depth, 1990), Book(
            "FUTURE", D("10199"), D("10200"), 1, 1, 1995)

    def open(self, id="p1", **changes):
        return self.j.open_position(id, "dated", self.long, self.short,
                                    *self.entry(), **dict(self.args, **changes))

    def test_round_trip(self):
        self.assertEqual(self.open(), "depth_checked_model")
        r = self.j.close_position("p1", *self.exit(), **self.exit_args)
        self.assertEqual(r["gross_cash"], D("400"))
        self.assertEqual(r["fees_cash"], D("33"))
        self.assertEqual(r["net_cash"], D("352"))
        self.assertEqual(self.j.summary()[("dated","depth_checked_model","RUB")]["wins"],1)

    def test_reopen_database(self):
        self.open()
        self.j.close()
        self.j = PaperJournal(self.path)
        self.assertEqual(self.j.summary()[("dated","depth_checked_model","RUB")]["open"],1)
        self.j.close_position("p1", *self.exit(), **self.exit_args)

    def test_indicative_separate(self):
        self.open()
        self.assertEqual(self.open("p2", units_verified=False), "indicative_only")
        self.j.close_position("p2", *self.exit(0), **self.exit_args)
        self.assertEqual(len(self.j.summary()),2)

    def test_duplicate_open(self):
        self.open()
        with self.assertRaises(IntegrityError):
            self.open("p2")

    def test_entry_depth(self):
        with self.assertRaises(ValueError):
            self.j.open_position("p1","dated",self.long,self.short,*self.entry(9),**self.args)

    def test_exit_depth(self):
        self.open()
        with self.assertRaises(ValueError):
            self.j.close_position("p1", *self.exit(9), **self.exit_args)

    def test_stale_entry(self):
        with self.assertRaises(ValueError):
            self.open(now_ms=2000)

    def test_double_close(self):
        self.open()
        self.j.close_position("p1", *self.exit(), **self.exit_args)
        with self.assertRaises(ValueError):
            self.j.close_position("p1", *self.exit(), **self.exit_args)

    def test_exit_before_entry(self):
        self.open()
        with self.assertRaises(ValueError):
            self.j.close_position("p1", *self.entry(), **dict(self.exit_args,now_ms=1000))

    def test_unverified_costs(self):
        self.assertEqual(self.open(costs_verified=False),"indicative_only")
