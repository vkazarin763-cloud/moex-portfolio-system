import copy
from datetime import date
from decimal import Decimal as D
import unittest
from unittest.mock import patch
from portfolio_engine.fundamentals import bank_financial_inputs as m

class BankInputs(unittest.TestCase):
    def test_cells(self):
        self.assertEqual(m.cells(' A   23   1 234,5    (4,0)\n','A',2),[D('1234.5'),D('-4')])
        self.assertEqual(m.cells(' A   1,0    —','A',2),[D(1),D(0)])
        for p in ['A   1,0', 'A   1,0   2,0\nA   1,0   2,0','A   typo  2,0']:
            with self.assertRaises(ValueError):m.cells(p,'A',2)
    def test_group_not_common(self):
        def b(a):return {k:[D(x),D(0)] for k,x in dict(owners_equity=a,perpetual='150').items()}
        ea={k:[D(x),D(0)] for k,x in dict(group_profit='1705.9',owners_profit='1707.4',ordinary_profit='1664.1',preferred_deduction='-33.6',perpetual_coupon_deduction='-9.7').items()}
        eb={k:[D(x),D(y)] for k,(x,y) in dict(group_profit=('1529.9','1307.3'),owners_profit=('1531.3','1308.4'),ordinary_profit=('1495','1274.8'),preferred_deduction=('-36.3','-33.6'),perpetual_coupon_deduction=('0','0')).items()}
        a=dict(balance=b('8351.6'),earnings=ea)
        i=dict(balance=b('9004.6'),earnings=eb,prior_interim_owner_equity=D('7872.4'),prior_interim_perpetual=D('150'))
        i['balance']['owners_equity'][1]=D('8351.6');i['balance']['perpetual'][1]=D('150')
        t=m.derive(a,i)
        self.assertEqual(t['ordinary_profit'],D('1884.3'))
        self.assertEqual(t['all_share_classes_equity_ex_perpetual'],D('8854.6'))
        self.assertEqual(t['historical_all_share_classes_roe_two_point_pct'].quantize(D('.01')),D('23.17'))
        self.assertNotIn('common_book',t)
        i['balance']['owners_equity'][1]+=D(1)
        with self.assertRaises(ValueError):m.derive(a,i)
    def test_bad_archive(self):
        _,h,p=m.SOURCES['1912839']
        with self.assertRaisesRegex(ValueError,'archive hash'):
            m.extract(b'wrong',dict(source={'sha256':h},pdf_sha256=p,months=12),'1912839')
    def test_new_source_blocked(self):
        a=dict(issuer=m.ISSUER,year=2025,months=12,ticker='SBER',approved=False,eligible=False,source={'url':'https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=123'})
        b=dict(a,year=2026,months=9)
        r=m.report({'progress':{'a':a,'b':b}},date(2026,12,25))
        self.assertEqual(r['status'],'blocked');self.assertFalse(r['valuation_packet_ready']);self.assertFalse(r['approved']);self.assertEqual(r['sources'],[])
    def test_no_stale_fallback(self):
        a=dict(issuer=m.ISSUER,year=2025,months=12)
        b=dict(a,year=2026,months=9)
        c=dict(a,year=2026)
        r=m.report({'progress':{'a':a,'b':b,'c':c}},date(2027,2,1))
        self.assertEqual(r['status'],'blocked')
        self.assertIn('newer full-year',r['blocker'])
    def test_no_lookahead(self):
        r=m.report({'progress':{}},date(2026,9,29))
        self.assertEqual(r['status'],'blocked');self.assertFalse(r['trading_enabled'])
