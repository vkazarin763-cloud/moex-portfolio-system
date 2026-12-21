import unittest

from portfolio_engine.fundamentals.pdf_metric_candidates import match_row,page_context,rows_from_words,match_positioned_row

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

    def test_ambiguous_space_grouped_row_is_rejected(self):
        for row in ("Итого выручка 712 773 694 768",
                    "Чистая прибыль 79 579 11 468",
                    "Выручка 12 345 678"):
            self.assertIsNone(match_row(row),row)

    def test_separate_cells_prevent_cross_column_merging(self):
        words=[(0,0,20,10,"Итого"),(22,0,55,10,"выручка"),
               (160,0,175,10,"712"),(178,0,193,10,"773"),
               (250,0,265,10,"694"),(268,0,283,10,"768")]
        result=match_positioned_row(words)
        self.assertEqual(result["values_in_printed_order"],["712773","694768"])
        self.assertEqual(result["column_method"],"separate_pdf_cells")
        self.assertEqual(result["numeric_cell_boxes"],[[160,0,193,10],[250,0,283,10]])

    def test_missing_cell_is_not_zero(self):
        words=[(0,0,40,10,"Выручка"),(160,0,175,10,"—"),(250,0,270,10,"100")]
        self.assertIsNone(match_positioned_row(words))
