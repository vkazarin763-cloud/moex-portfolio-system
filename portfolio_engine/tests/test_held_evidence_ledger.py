import unittest
from datetime import date
from decimal import Decimal as D
from unittest.mock import patch
from portfolio_engine.fundamentals.held_evidence_ledger import build,assert_research,stamp,action,artifact_digest_ok,source_ref,verify_numeric
TODAY=date(2026,12,25)
def coverage():
    return dict(research_only=True,trading_enabled=False,as_of=TODAY.isoformat(),paper_observed_at='2026-12-25T10:00:00Z',summary=dict(positions=2,gross_mark_rub='100'),rows=[
        dict(issuer='A',name='a',tickers=['AA'],route_candidate='bank_or_bank_group',position_count=1,gross_mark_rub='70',gross_weight_pct='70',latest_period='2026-06-30',forward_drivers_required=[],archive_issues=[],approved=False,eligible=False,valuation_packet_ready=False),
        dict(issuer='B',name='b',tickers=['BB'],route_candidate='agriculture',position_count=1,gross_mark_rub='30',gross_weight_pct='30',latest_period='2026-09-30',forward_drivers_required=[],archive_issues=[],approved=False,eligible=False,valuation_packet_ready=False)])
def module():return dict(research_only=True,trading_enabled=False,as_of=TODAY.isoformat(),rows=[])
def evidence(period='2026-06-30',kind='financial_historical'):return stamp(kind,period,[],{'profit':['10','9']},'million RUB')
class LedgerTest(unittest.TestCase):
    def test_missing_modules_not_primary(self):
        r=build({},coverage(),{},TODAY)
        self.assertEqual(r['summary']['numerical_primary_issuers'],0)
        self.assertEqual(r['summary']['current_period_issuers'],2)
        self.assertTrue(all(x['status']=='missing' for x in r['modules'].values()))
    def test_actual_numeric_weight_and_no_duplicate(self):
        with patch('portfolio_engine.fundamentals.held_evidence_ledger.rows_from',return_value=[('A','AA',evidence()),('A','AA',evidence())]):
            r=build({},coverage(),{'financial':('hash',module())},TODAY)
        self.assertEqual(r['summary']['numerical_primary_issuers'],1)
        self.assertEqual(D(r['summary']['numerical_primary_gross_pct']),D(70))
        self.assertEqual(r['rows'][0]['next_action'],'verify_common_equity_capital_and_forward_roe')
        self.assertFalse(r['rows'][0]['valuation_packet_ready'])
    def test_stale_source_not_current(self):
        with patch('portfolio_engine.fundamentals.held_evidence_ledger.rows_from',return_value=[('B','BB',evidence())]):
            r=build({},coverage(),{'cash':('hash',module())},TODAY)
        self.assertEqual(r['summary']['numerical_primary_issuers'],0)
    def test_identity_conflict_atomic_rejection(self):
        with patch('portfolio_engine.fundamentals.held_evidence_ledger.rows_from',return_value=[('A','AA',evidence()),('B','WRONG',evidence('2026-09-30'))]):
            r=build({},coverage(),{'financial':('hash',module())},TODAY)
        self.assertEqual(r['modules']['financial']['status'],'rejected')
        self.assertEqual(r['summary']['numerical_primary_issuers'],0)
    def test_recursive_no_trade_no_approval(self):
        for row in ({'approved':True},{'forecast_verified':True},{'eligible':None},{'verified_valuations':1}):
            with self.assertRaises(ValueError):assert_research(dict(research_only=True,trading_enabled=False,rows=[row]))
    def test_fresh_mismatch(self):
        with self.assertRaisesRegex(ValueError,'hash mismatch'):artifact_digest_ok({'fresh_sha256':'old'},'fresh','new')
    def test_revision(self):
        state={'progress':{'x':{'issuer':'A','ticker':'AA','approved':False,'eligible':False,'source':{'url':'u','sha256':'a'},'pdf_sha256':'b','year':2026,'months':6}}}
        with self.assertRaisesRegex(ValueError,'revision'):source_ref(state,'x','A','AA',{'source':{'url':'u','sha256':'c'},'pdf_sha256':'b'})
    def test_latest_insufficient_bank_evidence(self):
        self.assertEqual(action({'route_candidate':'bank_or_bank_group'},{'primary_historical'},False),'complete_financial_sector_inputs')
    def test_nonfinite(self):
        for x in ('NaN','Infinity','-Infinity'):
            with self.assertRaises(ValueError):verify_numeric({'cash':x})
    def test_bad_coverage_totals(self):
        c=coverage();c['summary']['gross_mark_rub']='99'
        with self.assertRaisesRegex(ValueError,'coverage totals'):build({},c,{},TODAY)
