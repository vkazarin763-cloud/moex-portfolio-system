from copy import deepcopy
from datetime import date
import json
from unittest import TestCase
from portfolio_engine.fundamentals.manual_filing_report import DEFAULT_EVIDENCE, review

class ManualFilingReportTests(TestCase):
    def setUp(self):
        self.evidence=json.loads(DEFAULT_EVIDENCE.read_text())
        self.state={'progress':{r['key']:{**r,'observations':{}} for r in self.evidence['rows']}}
        self.paper={'research_only':True,'trading_enabled':False,'book':{'positions':{
            'MRKU':{'issuer':'INN:6671163413','qty':20,'mark':'10'},
            'MRKP':{'issuer':'INN:5260200603','qty':-10,'mark':'10'},
            'ZZZ':{'issuer':'INN:9999999999','qty':1,'mark':'2'}}}}
        self.today=date(2026,12,25)
    def test_exact_document_review_and_arithmetic(self):
        before=deepcopy(self.state)
        result=review(self.state,self.evidence,self.paper,self.today)
        self.assertEqual(self.state,before)
        self.assertEqual(result['manually_checked_reports'],6)
        self.assertEqual(result['archive_counts']['issuer_count'],2)
        self.assertEqual(result['invalid_review_rows'],[])
        self.assertEqual([x['tickers'][0] for x in result['held_review_queue']],['MRKU','MRKP','ZZZ'])
        rows={r['ticker']:r for r in result['reviewed_issuers']}
        self.assertEqual(rows['MRKP']['provisional_ttm']['fcf_proxy'],7569190)
        self.assertEqual(rows['MRKU']['provisional_ttm']['fcf_proxy'],10486908)
        self.assertIn('comparative_reclassification_requires_reconciliation',rows['MRKU']['provisional_ttm']['limitations'])
        self.assertFalse(any(r['eligible'] for r in result['reviewed_issuers']))
        self.assertFalse(result['trading_enabled'])
    def test_hash_revision_blocks_result(self):
        r=self.evidence['rows'][2]; self.state['progress'][r['key']]['pdf_sha256']='a'*64
        result=review(self.state,self.evidence,self.paper,self.today)
        self.assertEqual(result['manually_checked_reports'],5)
        self.assertEqual(result['invalid_review_rows'][0]['reason'],'record revision')
    def test_archived_conflict_blocks_result(self):
        r=self.evidence['rows'][2];self.state['progress'][r['key']]['observations']={'cfo':{'value':1,'scale':3,'currency':'RUB'}}
        result=review(self.state,self.evidence,self.paper,self.today)
        self.assertEqual(result['invalid_review_rows'][0]['reason'],'archived value conflict')
    def test_duplicate_does_not_replace_valid(self):
        self.evidence['rows'].append(deepcopy(self.evidence['rows'][2]))
        result=review(self.state,self.evidence,self.paper,self.today)
        self.assertEqual(result['manually_checked_reports'],5)
        self.assertEqual(result['invalid_review_rows'][0]['reason'],'duplicate period')
    def test_invalid_flags_and_inputs(self):
        self.paper['trading_enabled']=True
        with self.assertRaises(ValueError):review(self.state,self.evidence,self.paper,self.today)
    def test_derived_capex_not_confused_with_explicit_row(self):
        k=self.evidence['rows'][0]['key'];self.state['progress'][k]['observations']={'cash_capex':{'value':30609959,'currency':'RUB','scale':3}, 'fcf_proxy':{}}
        result=review(self.state,self.evidence,self.paper,self.today)
        self.assertEqual(result['archive_counts']['explicit_capex_row'],0)
        self.assertEqual(result['archive_counts']['derived_cash_capex'],1)
    def test_old_period_is_not_current_research(self):
        result=review(self.state,self.evidence,self.paper,date(2027,12,25))
        self.assertEqual(result['held_review_queue'][0]['action'],'find_newer_primary_filing')
