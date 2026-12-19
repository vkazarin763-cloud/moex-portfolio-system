import unittest

from portfolio_engine.fundamentals.issuer_pdf_batch import nvtk_metrics, row_pair, NVTK_REVIEWED


class BatchTests(unittest.TestCase):
    def test_nvtk_rows(self):
        balance = [
            "Итого активы 3'589'106 3'740'785",
            "Итого капитал 2'842'305 2'848'001",
            "Долгосрочные заемные средства 216'915 210'274",
            "Текущая часть долгосрочных заемных средств 81'740 109'769",
        ]
        income = [
            "Итого выручка от реализации 1'445'593 1'545'851",
            "Прибыль до налога на прибыль 239'154 573'294",
            "Прибыль 186'033 500'211",
        ]
        self.assertEqual(nvtk_metrics(balance,income,["полученные от операционной деятельности 503'328 357'142"]),NVTK_REVIEWED)

    def test_reject_ambiguous_and_invalid_rows(self):
        for rows in (["Прибыль 1 2","Прибыль 3 4"],["Прибыль до налога 1 2"],[]):
            with self.assertRaises(ValueError):
                row_pair(rows,"Прибыль")
