import unittest
from datetime import date
from unittest.mock import patch
from portfolio_engine.fundamentals import bank_ownership_events as m

class BankOwnershipEventsTests(unittest.TestCase):
    def test_exact_hash_rejects_other_source(self):
        for key in m.SOURCES:
            with self.assertRaises(ValueError): m.pdf_from_blob(key,b'%PDF-fake')

    def test_exact_pages_require_markers(self):
        for key,markers in m.MARKERS.items():
            n=max(markers); pages=['']*n
            for j,words in markers.items():pages[j-1]=' '.join(words)
            m.verify_pages(key,b'',extract=lambda _: '\f'.join(pages))
            pages[n-1]=''
            with self.assertRaises(ValueError):m.verify_pages(key,b'',extract=lambda _: '\f'.join(pages))

    def test_all_or_nothing_and_chronology(self):
        with self.assertRaises(ValueError):m.build({},date(2026,12,20))
        with self.assertRaises(ValueError):m.build({},date(2026,12,25))

    def test_historical_ordinary_basis(self):
        row=m.mbnk_historical()
        self.assertEqual(row['historical_ttm']['ordinary_profit'],13400)
        self.assertEqual(row['historical_ttm']['owner_profit'],17111)
        self.assertEqual(row['historical_ttm']['historical_roe_proxy_pct'],'12.61')
        self.assertEqual(row['nine_month_2026']['owner_equity_ex_perpetual'],109767)
        self.assertEqual(row['nine_month_2026']['issued_less_weighted_average'],83656)
        self.assertIsNone(row['verified_fair_value_rub'])
        self.assertFalse(row['eligible'])
        with self.assertRaises(ValueError): m.ordinary(12140,2009,2,10130)

    def test_transaction_not_share_value(self):
        row=m.structural_event()
        self.assertEqual(row['issued_to_catalytic'],169600000)
        self.assertEqual(row['additional_preemption_shares'],25)
        self.assertEqual(row['issuer_estimated_effective_additional_shares'],84800000)
        self.assertEqual(row['issuer_estimated_effective_dilution_pct_new_total'],'2.97')
        self.assertEqual(row['blocker'],'post_reporting_acquisition_and_share_issue_requires_pro_forma')
        self.assertIsNone(row['verified_fair_value_rub'])
        self.assertFalse(row['approved'])

    def test_success_always_research(self):
        with patch.object(m,'pdf_from_blob',return_value=b''),patch.object(m,'verify_pages'):
            out=m.build(dict.fromkeys(m.SOURCES,b''),date(2026,12,25))
        self.assertTrue(out['research_only'])
        self.assertFalse(out['trading_enabled'])
        self.assertEqual(out['summary']['verified_valuations'],0)

