import unittest
from decimal import Decimal as D
from portfolio_engine.fundamentals.held_financial_sector import reviewed_mbnk_prior, validate, nrow, extract
class FinancialSectorTest(unittest.TestCase):
    def test_exact_reconciled_correction(self):
        r={k:[D(x),D(y)] for k,x,y in [('group_profit',12144,9465),('owner_profit',12140,9450),('minority_profit',4,6)]}
        reviewed_mbnk_prior(r)
        self.assertEqual(r['group_profit'][1],D(9466))
        self.assertEqual(r['owner_profit'][1],D(9460))
        r['owner_profit'][1]=D(9480)
        with self.assertRaises(ValueError):reviewed_mbnk_prior(r)
    def test_balance_profit_identity(self):
        r={k:[D(x),D(x)] for k,x in {'group_profit':13,'owner_profit':10,'minority_profit':3,'total_equity':50,'owner_equity':45,'minority_equity':5,'assets':90,'liabilities':40}.items()}
        validate(r,'MBNK')
        r['group_profit'][0]=D(12)
        with self.assertRaisesRegex(ValueError,'profit attribution'):validate(r,'MBNK')
        r['group_profit'][0]=D(13);r['assets'][1]=D(91)
        with self.assertRaisesRegex(ValueError,'balance identity'):validate(r,'MBNK')
    def test_four_column_order(self):
        l={'label':'Прибыль','n':4,'indices':[0,2],'percent':False,'section':None}
        self.assertEqual(nrow('Прибыль  12,5  4,0  10,0  3,0',l,9),[D(12500),D(10000)])
    def test_revision(self):
        with self.assertRaisesRegex(ValueError,'archive hash'):extract(b'x',{'raw_sha256':'invalid'},None)
