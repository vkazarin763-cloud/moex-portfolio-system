import unittest

from portfolio_engine.fundamentals.document_classifier import (
    DocumentKind, ReportingBasis, classify_disclosure,
)


class DocumentClassifierTests(unittest.TestCase):
    def test_ifrs_annual_report_is_extractable(self):
        result = classify_disclosure("Годовой отчет по МСФО за 2024 год")
        self.assertEqual(result.kind, DocumentKind.ANNUAL_REPORT)
        self.assertEqual(result.reporting_basis, ReportingBasis.IFRS)
        self.assertEqual(result.reporting_year, 2024)
        self.assertTrue(result.requires_financial_extraction)

    def test_ras_interim_statement_detects_quarter(self):
        result = classify_disclosure("Промежуточная бухгалтерская отчетность РСБУ за 2 квартал 2025")
        self.assertEqual(result.kind, DocumentKind.INTERIM_REPORT)
        self.assertEqual(result.reporting_basis, ReportingBasis.RAS)
        self.assertEqual(result.reporting_year, 2025)
        self.assertEqual(result.reporting_quarter, 2)

    def test_dividend_is_not_sent_to_financial_extractor(self):
        result = classify_disclosure("Рекомендации по выплате дивидендов за 2024 год")
        self.assertEqual(result.kind, DocumentKind.DIVIDEND)
        self.assertFalse(result.requires_financial_extraction)

    def test_unknown_title_is_not_guessed_as_financial(self):
        result = classify_disclosure("Устав в новой редакции")
        self.assertEqual(result.kind, DocumentKind.OTHER)
        self.assertFalse(result.requires_financial_extraction)

    def test_audit_document_is_flagged(self):
        result = classify_disclosure("Заключение независимого аудитора")
        self.assertEqual(result.kind, DocumentKind.AUDIT_REPORT)
        self.assertTrue(result.audited)
        self.assertFalse(result.requires_financial_extraction)

    def test_material_event_does_not_false_match_ras(self):
        result = classify_disclosure("Раскрытие существенного факта")
        self.assertEqual(result.kind, DocumentKind.MATERIAL_EVENT)
        self.assertEqual(result.reporting_basis, ReportingBasis.UNKNOWN)

    def test_empty_title_rejected(self):
        with self.assertRaises(ValueError):
            classify_disclosure("  ")


if __name__ == "__main__":
    unittest.main()
