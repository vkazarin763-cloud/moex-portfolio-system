import unittest
from portfolio_engine.fundamentals.held_reporting_basis import flags,classify,apply_scope,overlay
def c(t):return classify(flags(t,3,'native_text'))
class ReportingBasisTest(unittest.TestCase):
    def test_explicit_non_ifrs_overrides_underlying_assertion(self):
        r=c('Отчетность подготовлена в соответствии с МСФО. Раскрываемая промежуточная сокращенная консолидированная финансовая отчетность не является промежуточной сокращенной финансовой отчетностью, подготовленной в соответствии со стандартом МСФО (IAS) 34.')
        self.assertEqual(r['basis'],'explicit_not_ifrs')
        self.assertFalse(r['assurance_complete'])
    def test_ordinary_condensed_report_not_limited(self):
        r=c('Сокращенная консолидированная финансовая отчетность подготовлена в соответствии с требованиями стандарта МСФО (IAS) 34. Отчетность не включает всей информации, которая требуется в годовой отчетности.')
        self.assertEqual(r['basis'],'ifrs_basis_assertion_observed')
    def test_ordinary_negative_not_non_ifrs(self):
        r=c('Продукт не является операционным сегментом в соответствии с требованиями стандарта МСФО.')
        self.assertEqual(r['basis'],'basis_not_established')
    def test_qualifier_separate_from_basis(self):
        r=c('Вывод с оговоркой. Отчетность подготовлена в соответствии со стандартом МСФО (IAS) 34.')
        self.assertEqual(r['review'],'qualified_opinion_or_review_text')
        self.assertEqual(r['basis'],'ifrs_basis_assertion_observed')
        self.assertEqual(apply_scope({},r),'verify_auditor_qualification_and_perimeter')
    def test_summary_not_complete(self):
        r=c('Обобщенная публикуемая консолидированная финансовая отчетность. Подготовлена в соответствии с МСФО.')
        self.assertEqual(r['basis'],'summary_disclosure')
    def test_normal_review_not_disclaimer(self):
        r=c('Мы провели обзорную проверку. Следовательно, мы не выражаем аудиторское мнение.')
        self.assertEqual(r['review'],'review_text_no_qualification_detected')
    def test_redacted_precedence(self):
        r=classify(flags('Отчетность подготовлена в соответствии с МСФО. Аудитор составил немодифицированное заключение.',1,'ocr'),redacted=True)
        self.assertEqual(r['basis'],'redacted_current_disclosure')
        self.assertEqual(apply_scope({},r),'recover_complete_primary_disclosure')
    def test_unknown_not_cleared(self):
        r=c('No statement text')
        self.assertEqual(r['basis'],'basis_not_established')
        self.assertEqual(apply_scope({},r),'verify_reporting_basis_or_ocr_signal')
    def test_overlay_no_approval_and_keep_numeric(self):
        base=dict(research_only=True,trading_enabled=False,as_of='2026-12-25',paper_observed_at='2026-12-25T10:00:00Z',summary=dict(numerical_primary_issuers=1,verified_valuations=0),rows=[dict(issuer='A',tickers=['AA'],effective_period='2026-06-30',primary_numeric=True,next_action='historical',approved=False,eligible=False,valuation_packet_ready=False)])
        r=dict(research_only=True,trading_enabled=False,as_of=base['as_of'],paper_observed_at=base['paper_observed_at'],summary={'verified_valuations':0},rows=[dict(issuer='A',tickers=['AA'],period='2026-06-30',status='assessed',assessment=c('Вывод с оговоркой'),next_action='review')])
        o=overlay(base,r)
        self.assertEqual(o['rows'][0]['next_action'],'review')
        self.assertEqual(o['rows'][0]['next_action_before_scope_review'],'historical')
        self.assertEqual(o['summary']['numerical_primary_issuers'],1)
        self.assertFalse(o['rows'][0]['valuation_packet_ready'])
        self.assertEqual(base['rows'][0]['next_action'],'historical')
