"""Synthetic-only regression of both reviewed sizing policies. Run inside adaptive/."""
from decimal import Decimal as D
from pathlib import Path
import runpy
import sys
import unittest

sys.path.insert(0,str(Path.cwd()))
from allocation.planner import fee
capacity = runpy.run_path("../dynamic/portfolio_engine/paper/lot_budget.py")["capacity"]


class StockSizing(unittest.TestCase):
    def lots(self, capital, available, lot=10):
        return capacity(initial=D(capital),equity=D(capital),available=D(available),
                        sector_used=D(0),bid=D("49.98"),ask=D(50),lot=lot,depth_shares=100)

    def test_cash_reserve(self):
        # 2000 reserve plus 500 gross plus 0.15 fee.
        self.assertEqual(self.lots(10000,"2500.14"),0)
        self.assertEqual(self.lots(10000,"2500.15"),1)
        self.assertEqual(self.lots(100,100),0)

    def test_flows(self):
        self.assertEqual([self.lots(x,x) for x in (10000,12500,15000,10000)],[1,2,2,1])
        for lot in (0,0.5,True):
            with self.assertRaises(ValueError):
                self.lots(10000,10000,lot)

    def test_rounding(self):
        rates={"BUY":0,"SELL":28,"exchange":3}
        self.assertEqual(fee(rates,"BUY",50001),16)
        self.assertEqual(fee(rates,"SELL",50001),157)


if __name__=="__main__":
    unittest.main()
