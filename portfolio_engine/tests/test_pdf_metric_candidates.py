import unittest

from portfolio_engine.fundamentals.pdf_metric_candidates import match_row,page_context,rows_from_words

class MetricCandidateTests(unittest.TestCase):
    def test_exact_row_with_note(self):
        item=match_row("Выручка 5,6 807,186 703,741")
        self.assertEqual(item["metric"],"revenue")
        self.assertEqual(item["values_in_printed_order"],["807186","703741"])
        self.assertEqual(item["note"],"5,6")

    def test_negative_and_thousands(self):
        self.assertEqual(match_row("Прибыль за год 117 839 (61 162)")["values_in_printed_order"],["117839","-61162"])

    def test_distractors_and_missing_values(self):
        for row in ("Прибыль до налога 10 20","Выручка — 100","Итого капитала и обязательств 500 600","Выручка"):
            self.assertIsNone(match_row(row))

    def test_context_is_not_a_verification(self):
        self.assertEqual(page_context("Отчет о финансовом положении 2025 2024 млн руб.")["unit_hints"],["RUB_million"])
        self.assertEqual(page_context("Примечание")["years_present"],[])

    def test_word_geometry(self):
        self.assertEqual(rows_from_words([(0,0,10,10,"Выручка"),(20,0,30,10,"100"),(40,0,50,10,"200")]),["Выручка 100 200"])
