import unittest

from portfolio_engine.fundamentals.issuer_pdf_batch import nvtk_metrics, row_pair, NVTK_REVIEWED, reviewed_nv_snapshot, NVTK_SNAPSHOT_SHA256, hydr_metrics, HYDR_REVIEWED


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

    def test_disclosed_report_is_not_ranked_as_ifrs(self):
        item=reviewed_nv_snapshot(NVTK_SNAPSHOT_SHA256)
        self.assertEqual(item["status"],"reviewed_disclosed_non_ifrs")
        self.assertNotIn("quality",item)
        self.assertEqual(item["metrics"],NVTK_REVIEWED)
        with self.assertRaises(ValueError):
            reviewed_nv_snapshot("0"*64)

    def test_hydr_normalized_borrowings_exclude_leases(self):
        balance=[
            ("ИТОГО АКТИВЫ","1 756 059","1 365 732"),
            ("ИТОГО КАПИТАЛ","703 593","585 304"),
            ("Долгосрочные заемные средства","477 190","396 487"),
            ("долгосрочных заемных средств","297 322","171 007"),
        ]
        income=[("Выручка","663 772","579 817"),("Прибыль / (убыток) за год","117 839","(61 162)")]
        cash=[("деятельности","157 264","117 195")]
        debt=[("Обязательства по аренде","2 978","3 020")]
        self.assertEqual(hydr_metrics(balance,income,cash,debt),HYDR_REVIEWED)


    def test_mts_ifrs_rows_and_negative_parent_equity(self):
        from portfolio_engine.fundamentals.issuer_pdf_batch import mts_metrics, MTSS_REVIEWED
        assets=["ИТОГО АКТИВЫ 1,768,424 1,516,963"]
        capital=["Итого капитал 16,958 (11,234)",
                 "Капитал акционеров Компании (11,717) (37,679)",
                 "Долговые обязательства 23 334,315 270,004",
                 "Долговые обязательства 23 378,742 401,775",
                 "Обязательства по аренде 24 92,364 98,411"]
        income=["Выручка 5,6 807,186 703,741",
                "Прибыль за год от продолжающейся деятельности 38,637 31,519",
                "Прибыль за год 38,637 51,300"]
        cash=["Чистый приток денежных средств от операционной деятельности 274,431 158,959"]
        metrics,parent_equity=mts_metrics(assets,capital,income,cash)
        self.assertEqual(metrics,MTSS_REVIEWED)
        self.assertEqual(parent_equity,{2025:-11717,2024:-37679})
        with self.assertRaises(ValueError):
            mts_metrics(assets,capital,income,cash+cash)
