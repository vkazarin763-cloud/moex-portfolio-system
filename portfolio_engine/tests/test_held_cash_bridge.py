import unittest
from decimal import Decimal as D
from portfolio_engine.fundamentals.held_cash_bridge import read_row, bridge, extract

class CashBridgeTest(unittest.TestCase):
    def test_exact_row_and_units(self):
        self.assertEqual(read_row('Покупки  21  (1 000)  (2 000)',[1,'Покупки'],3),[D('-1'),D('-2')])
    def test_split_label_and_note(self):
        self.assertEqual(read_row('Платежи по\n аренде  4  (999)  (120)',[1,'Платежи по','аренде'],6),[D('-999'),D('-120')])
    def test_split_label_cell_line(self):
        self.assertEqual(read_row('Чистый поток\n  1 020  1 005\n деятельности',[1,'Чистый поток','деятельности'],6),[D('1020'),D('1005')])
    def test_duplicate_and_extra_columns(self):
        for s in ('Покупки  1  2\nПокупки  1  2','Покупки  100  200  300','Покупки  1'):
            with self.assertRaises(ValueError):read_row(s,[1,'Покупки'],6)
    def test_no_double_count(self):
        f=bridge({'cfo':[D(12),D(10)],'ppe':[D(-2),D(-3)],'intangibles':[D(-1),D(-1)],'acquisitions':[D(-15),D(-5)]})
        self.assertEqual(f['cfo_less_purchases'],[D(9),D(6)])
        self.assertEqual(f['cfo_less_purchases_and_acquisitions'],[D(-6),D(1)])
    def test_revision(self):
        with self.assertRaisesRegex(ValueError,'archive hash'):extract(b'x',{'raw_sha256':'invalid'})
