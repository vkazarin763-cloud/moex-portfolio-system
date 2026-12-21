import unittest

from portfolio_engine.fundamentals.issuer_pdf_pilot import REVIEWED, extract_metrics


class IssuerPdfPilotTests(unittest.TestCase):
    def setUp(self):
        # Reviewed figures, with intentionally similar distractor rows.
        self.balance = [
            "Итого активов 663,888 592,470",
            "Итого капитала, причитающегося акционерам Компании 239,618 164,585",
            "Итого капитала 239,793 164,722",
            "Кредиты и облигации 21 119,062 169,962",
            "Кредиты и облигации 21 209,715 161,661",
            "Итого капитала и обязательств 663,888 592,470",
        ]
        self.cash = [
            "Денежные средства от операционной деятельности до уплаты налога 150,944 128,340",
            "Денежные средства от операционной деятельности 93,114 92,717",
        ]
        self.revenue = ["Выручка 573,628 507,689"]
        self.equity = [
            "Прибыль за отчетный год 84,430 84,430 39 84,469",
            "Прибыль за отчетный год 114,205 114,205 38 114,243",
        ]

    def test_exact_reviewed_rows(self):
        self.assertEqual(extract_metrics(self.balance, self.cash, self.revenue, self.equity), REVIEWED)

    def test_navigation_marker_is_not_a_financial_value(self):
        rows = ["06\u2002 " + self.equity[0], self.equity[1]]
        self.assertEqual(extract_metrics(self.balance, self.cash, self.revenue, rows), REVIEWED)

    def test_rejects_missing_or_revised_data(self):
        with self.assertRaises(ValueError):
            extract_metrics(self.balance, [], self.revenue, self.equity)
        with self.assertRaises(ValueError):
            extract_metrics(self.balance, self.cash, ["Выручка 573,629 507,689"], self.equity)


if __name__ == "__main__":
    unittest.main()
