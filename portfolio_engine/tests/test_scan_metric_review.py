import unittest
from unittest.mock import patch
from types import SimpleNamespace
from portfolio_engine.fundamentals.scan_metric_review import reviewed_row
from portfolio_engine.fundamentals.reviewed_pdf_evidence import reviewed_record

class ScanReviewTests(unittest.TestCase):
    def test_exact_row_accepts_grouped_values(self):
        pair,raw=reviewed_row("Выручка 24 663 772 579 817","выручка","24",(663772,579817))
        self.assertEqual(pair,(663772,579817))
        self.assertEqual(raw,"Выручка 24 663 772 579 817")

    def test_negative_and_wrong_value(self):
        self.assertEqual(reviewed_row("Прибыль / (убыток) за год 117 839 (61 162)","прибыль / (убыток) за год","",(117839,-61162))[0],(117839,-61162))
        for row in ("Выручка 24 663 773 579 817","Выручка 24 663 772","Выручка 25 663 772 579 817"):
            with self.assertRaises(ValueError):
                reviewed_row(row,"выручка","24",(663772,579817))

    def test_reviewed_evidence_fails_closed(self):
        snap=SimpleNamespace(ticker="YDEX",source={"url":"https://example.com"},content=b"wrong")
        with self.assertRaises(ValueError):
            reviewed_record(snap)

    def test_ocr_missing_thousands_separator(self):
        pair,_=reviewed_row("ИТОГО АКТИВЫ 1756 059 1 365 732","итого активы","",(1756059,1365732))
        self.assertEqual(pair,(1756059,1365732))
        with self.assertRaises(ValueError):
            reviewed_row("ИТОГО АКТИВЫ 1756 059 1 365 733","итого активы","",(1756059,1365732))
