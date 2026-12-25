from datetime import date
from decimal import Decimal as D
import json
import unittest
from portfolio_engine.fundamentals import fresh_primary_sources as f
from portfolio_engine.fundamentals import held_fundamental_coverage as c

class FreshPrimary(unittest.TestCase):
    def test_cells(self):
        m=dict(label='Выручка',n=4,indices=[2,3],prior_line=None,percentage_columns=False)
        self.assertEqual(f.cells('Выручка  12  3  4  5 000  6 000',m,6),[D(5000),D(6000)])
        with self.assertRaises(ValueError):f.cells('Выручка  1  2  3  4\nВыручка  1  2  3  4',m,6)
        with self.assertRaises(ValueError):f.cells('Выручка  1  2  bad  4',m,6)
    def test_continuation_and_decimal(self):
        m=dict(label='деятельности',n=2,indices=[0,1],prior_line='Чистый приток',percentage_columns=False)
        self.assertEqual(f.cells('Чистый приток\n деятельности  2,345  (1,234)\n Другое\n деятельности  3  4',m,3),[D(2345),D(-1234)])
        m.update(label='Чистая прибыль',n=4,indices=[2,3],prior_line=None,percentage_columns=True)
        self.assertEqual(f.cells('Чистая прибыль  10,0  20,0  -50,0%  225,2  280,8  -19,8%',m,9),[D('225.2'),D('280.8')])
    def test_source_revision_and_period(self):
        s=json.loads(f.CATALOG.read_text())[0]
        with self.assertRaisesRegex(ValueError,'source revision'):f.extract(b'bad',s,None)
        f.identity_check('Яндекс консолидированная отчетность 30 июня 2026 года МСФО',s)
        with self.assertRaisesRegex(ValueError,'period missing'):f.identity_check('Яндекс консолидированная отчетность 30 июня 2025 года МСФО',s)
        with self.assertRaisesRegex(ValueError,'issuer/scope missing'):f.identity_check('Другая компания 30 июня 2026 года МСФО',s)
    def test_coverage_fresh_partial_distinction(self):
        cat={r['ticker']:r for r in json.loads(f.CATALOG.read_text())}
        def complete(t):
            r=dict(cat[t]);r.update(status='primary_partial_disclosure_only' if r['partial'] else 'primary_historical_fields_only',approved=False,eligible=False,valuation_packet_ready=False)
            return r
        result=dict(as_of='2026-12-25',summary={},rows=[dict(issuer=cat[t]['issuer'],tickers=[t],position_count=1,fresh_archive=False,latest_period='2025-12-31',route_candidate='technology') for t in ('YDEX','UPRO')])
        fresh=dict(as_of=result['as_of'],research_only=True,trading_enabled=False,rows=[complete('YDEX'),complete('UPRO')])
        c.attach_fresh(result,fresh)
        self.assertEqual(result['summary']['fresh_period_sources_including_partial'],2)
        self.assertEqual(result['summary']['fresh_period_sources_excluding_new_partial'],1)
        self.assertEqual(result['rows'][1]['next_action'],'review_partial_disclosure')
        fresh['rows'][0]['pdf_sha256']='a'*64
        with self.assertRaisesRegex(ValueError,'metadata mismatch'):c.attach_fresh(result,fresh)
    def test_units_fail_closed(self):
        self.assertTrue(f.units('В миллионах российских рублей\nОтчет',6))
        self.assertFalse(f.units('В миллиардах российских рублей',6))
    def test_catalog_binding(self):
        cat=json.loads(f.CATALOG.read_text())
        self.assertEqual(len(cat),12)
        self.assertEqual(len({r['issuer'] for r in cat}),11)
        self.assertEqual(sum(r['partial'] for r in cat),1)
