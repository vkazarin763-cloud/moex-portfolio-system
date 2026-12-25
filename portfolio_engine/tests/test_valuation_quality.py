"""Invented fixtures for arithmetic only."""
from datetime import date
from decimal import Decimal as D
from unittest import TestCase

from portfolio_engine.fundamentals.valuation_quality import ISSUERS, assess

DAY = date(2026, 12, 25)
END = '2026-09-30'


def fixture(ticker):
    scope = [ISSUERS[ticker], 'IFRS', 'RUB', 'million', 'ordinary']
    snapshot = dict(shares=10, diluted_shares=10, price=50, ofz10y='.10', equity_spread='.10')
    if ticker == 'SBER':
        period = dict(common_book=500, normalized_roe='.16', payout='.4', capital_payout_limit='.5')
    else:
        snapshot.update(after_tax_debt_spread='.05', debt_weight='.2')
        period = dict(tariff_revenue=500, cash_opex=200, operating_tax=30, delta_wc=5, capex=75,
                      debt=100, excess_cash=10, net_debt=90, minorities=5, other_claims=5,
                      nonoperating_assets=0, distribution_per_share=2)
    flags = ('perimeter ordinary_rights period_bridge independent_review roe_book_basis '
             'terminal_full_payout_capacity tariff_order capex_plan lease_basis sustainable_run_rate '
             'stressed_distribution_capacity')
    return dict(research_only=True, trading_enabled=False, ticker=ticker, scope=scope,
                as_of=DAY.isoformat(), period_end=END, confirmed=dict.fromkeys(flags.split(), True),
                inputs={k: dict(value=v, date=END if k in period else DAY.isoformat(),
                                published=DAY.isoformat(), seen=DAY.isoformat(), scope=scope,
                                locator='test', url='https://example.invalid/test', sha256='a'*64)
                        for k, v in {**snapshot, **period}.items()})


class QualityTests(TestCase):
    def test_grid(self):
        r = assess('MRKP', fixture('MRKP'), DAY)
        stress, cautious, flat = r['scenarios']
        self.assertAlmostEqual(flat['value_rub'], (D(190)/D('.19')-100)/10)
        self.assertAlmostEqual(flat['gross_1y_if_converges'], D('.84'))
        self.assertLess(stress['value_rub'], cautious['value_rub'])
        self.assertLess(cautious['value_rub'], flat['value_rub'])
        self.assertTrue(all(x['value_plus_100bp'] < x['value_rub'] for x in r['scenarios']))
        self.assertFalse(r['eligible'])

    def test_bank(self):
        p = fixture('SBER')
        rows = assess('SBER', p, DAY)['scenarios']
        self.assertEqual(len(rows), 3)
        self.assertNotIn('fcff_million', rows[0])
        self.assertLess(rows[-1]['value_rub'], 50)
        p['inputs']['capital_payout_limit']['value'] = '.3'
        self.assertEqual(assess('SBER', p, DAY)['blockers'], ['capital_capacity'])

    def test_no_partial_results(self):
        for key, value in [('net_debt', 0), ('shares', 11), ('price', 'NaN'), ('capex', 250),
                           ('distribution_per_share', 15), ('ofz10y', None)]:
            with self.subTest(key=key):
                p = fixture('MRKU')
                p['inputs'][key]['value'] = value
                self.assertEqual(assess('MRKU', p, DAY)['scenarios'], [])

    def test_lineage(self):
        for field, value in [('date', '2025-12-31'), ('published', '2026-12-26'),
                             ('seen', '2027-01-01'), ('sha256', 'x'), ('scope', ['USD'])]:
            p = fixture('MRKP')
            p['inputs']['debt'][field] = value
            self.assertTrue(assess('MRKP', p, DAY)['blockers'])
        p = fixture('MRKP')
        p['confirmed']['perimeter'] = False
        self.assertTrue(assess('MRKP', p, DAY)['blockers'])
        self.assertTrue(assess('MRKU', fixture('MRKP'), DAY)['blockers'])
