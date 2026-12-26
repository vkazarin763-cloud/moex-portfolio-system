import unittest
from datetime import date
from decimal import Decimal as D
from unittest.mock import patch
from portfolio_engine.fundamentals import grid_regional_tariff_history as g

class GridHistoryTests(unittest.TestCase):
    def row(self):
        return {k:[D(v)]*3 for k,v in dict(gross=100,own=40,enes=20,loss=10,tso=30,volume=50,tariff=2).items()}
    def test_components_and_volume(self):
        g.validate_branch(self.row())
        for key,value in [('own',101),('volume',49),('loss',1),('tariff',-1)]:
            row=self.row(); row[key][2]=D(value)
            with self.assertRaises(ValueError):g.validate_branch(row)
    def test_archive_revision(self):
        with self.assertRaisesRegex(ValueError,'revision'):g.members(b'corrupted',g.SOURCES['MRKU'])
    def test_table_ambiguity(self):
        self.assertEqual(g.table_row('A   1 000,5   2','A',2),[D('1000.5'),D(2)])
        with self.assertRaises(ValueError):g.table_row('A   1   2\nA   3   4','A',2)
        with self.assertRaises(ValueError):g.table_row('A   -1   2','A',2)
    def test_own_vs_gross_and_physical(self):
        row=self.row();row['branch']='A'
        r=g.report_company('MRKU',[row],self.row(),D(51))
        self.assertEqual(r['own_share_of_gross_pct'],'40.000')
        self.assertEqual(r['pass_through_cost_book_million_rub'],'60.000')
        self.assertEqual(r['physical_minus_regulated_volume_million_kwh'],'1.000')
        self.assertFalse(r['verified_2027_tariff'])
        self.assertFalse(r['verified_corporate_ifrs_forecast'])
    def test_centre_volume_interval(self):
        row=self.row();row['branch']='A'
        r=g.report_company('MRKP',[row],self.row())
        lo,hi=map(D,r['volume_rounding_interval_million_kwh'])
        self.assertLess(lo,D(50));self.assertGreater(hi,D(50))
        agg=self.row();agg['volume'][2]=D(55)
        with self.assertRaisesRegex(ValueError,'implied'):g.report_company('MRKP',[row],agg)
    def test_cutoff_and_fail_closed(self):
        with self.assertRaises(ValueError):g.build(date(2026,12,25))
        with patch.object(g,'get_raw',side_effect=OSError('unavailable')):
            r=g.build(date(2026,12,26))
        self.assertEqual(r['summary']['verified_historical_regulatory_books'],0)
        self.assertEqual(r['summary']['approved_valuations'],0)
        self.assertFalse(r['trading_enabled'])
        self.assertTrue(all(x['status']=='blocked' for x in r['rows']))
