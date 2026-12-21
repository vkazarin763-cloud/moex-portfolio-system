import unittest
from portfolio_engine.cashflows.statements import ras, ifrs, pdf_pages

RAS="""ИНН 0123456789
Отчет о движении денежных средств
Форма по ОКУД 0710005
Единица измерения тыс. руб. по ОКЕИ 384
За 2025 год За 2024 год
Сальдо денежных потоков от текущих операций  4100  1 200   900
Приобретение внеоборотных активов  4221  (1 400)    (400)"""
GROUP="""Группа Пример МСФО
Консолидированный отчет о движении денежных средств за 2025 год
Млн руб. 2025  2024
Денежные средства от операционной деятельности  2,400  100
Налог уплаченный    (400)  (30)
Денежные средства от операционной деятельности, нетто  2,000  70
Инвестиционная деятельность
Приобретение основных средств  (300)   (50)
Приобретение нематериальных активов  (80)   (20)
"""


class Statements(unittest.TestCase):
    def test_ras(self):
        self.assertEqual(ras([RAS],"0123456789",2025)["fcf_proxy"],-200)
        for key in ["384","тыс.","0123456789","2024","(1 400)","0710005"]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                ras([RAS.replace(key,"385")],"0123456789",2025)

    def test_group(self):
        r=ifrs([GROUP],"Пример",2025)
        self.assertEqual((r["cfo"],r["fcf_proxy"],r["scale"]),(2000,1620,6))
        self.assertNotIn("okei",r)
        for key in ["МСФО","Пример","руб.","2024","Консолидированный","2,000"]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                ifrs([GROUP.replace(key,"-")],"Пример",2025)
        with self.assertRaises(ValueError):
            ifrs([GROUP,GROUP],"Пример",2025)

    def test_missing_not_zero(self):
        for key in ["(300)","(80)","нематериальных"]:
            r=ifrs([GROUP.replace(key,"-")],"Пример",2025)
            self.assertNotIn("fcf_proxy",r)
        with self.assertRaises(ValueError):
            pdf_pages(b"not a report")
