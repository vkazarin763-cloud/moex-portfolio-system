from datetime import date
from unittest import TestCase
from portfolio_engine.fundamentals.forecast_actuals_watch import watch,IDENTITIES

class ForecastActualsWatch(TestCase):
    def row(self):
        return dict(issuer=IDENTITIES['YDEX'],ticker='YDEX',year=2027,months=12,approved=False,eligible=False,
                    source=dict(retrieved_at='2028-03-01T10:00:00Z',sha256='a'*64,url='https://example.test/annual.pdf'),
                    pdf_sha256='b'*64,identity_candidate={'alias':'issuer'},ifrs_indicator=True)
    def test_future_not_scored(self):
        r=watch({'progress':{'x':self.row()}},date(2026,12,26))
        self.assertEqual(r['summary']['pending_horizon'],15);self.assertEqual(r['summary']['independently_verified_actuals'],0)
    def test_later_source_needs_independent_review(self):
        r=watch({'progress':{'x':self.row()}},date(2028,3,2))
        self.assertEqual(r['summary']['candidates_for_review'],1);self.assertEqual(r['summary']['missing_closed_year_sources'],4)
        self.assertTrue(all(not x['actual_verified'] for x in r['rows']))
    def test_source_before_year_end_or_future_excluded(self):
        for day in ('2027-12-30T00:00:00Z','2028-03-04T00:00:00Z'):
            v=self.row();v['source']['retrieved_at']=day
            self.assertEqual(watch({'progress':{'x':v}},date(2028,3,2))['summary']['candidates_for_review'],0)
