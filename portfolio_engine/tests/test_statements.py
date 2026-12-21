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


class AnnualReview(unittest.TestCase):
    def test_split_currency(self):
        from portfolio_engine.cashflows.annual import compare
        h="Группа Пример МСФО Консолидированный отчет о движении денежных средств за 2025 год\n2025 2024 млн долл. США млн долл. США\n"
        p=h+"Операционная деятельность\nНалог   (10)   (1)\nЧистый приток денежных средств от операционной деятельности  500   200\n15"
        q=h+"Инвестиционная деятельность\nПриобретение основных средств и нематериальных активов  (300)   (100)"
        r=ifrs([p,q],"Пример",2025)
        self.assertEqual((r["currency"],r["fcf_proxy"],r["last_page"]),("USD",200,2))
        with self.assertRaises(ValueError):
            ifrs([p,q.replace("США","руб.")],"Пример",2025)
        a=dict(currency="USD",value="500",scale=6)
        b=dict(currency="RUB",value="0.5",scale=9)
        self.assertEqual(compare(a,b),"unavailable")
        a.update(currency="RUB")
        self.assertEqual(compare(a,b),"within_rounding")
        a.update(value="551")
        self.assertEqual(compare(a,b),"conflict")

    def test_rotation(self):
        from datetime import date
        from portfolio_engine.cashflows.annual import rotation,roster
        groups=roster()
        a=rotation(groups,date(2026,12,21))
        self.assertEqual(a,rotation(groups,date(2026,12,27)))
        self.assertFalse(set(a)&set(rotation(groups,date(2026,12,28))))
        self.assertEqual(len({groups[t]["issuer_key"] for t in a}),5)

    def test_rfsd_scope(self):
        from portfolio_engine.cashflows.annual import reconcile
        h=dict(basis="RAS_legal_entity",unit="thousand RUB",cfo_4100="1000",signed_4221="-2000")
        p={"4100":1,"4221":-2,"scale":6}
        self.assertEqual(reconcile(p,h),"match")
        h.update(signed_4221="2000")
        self.assertEqual(reconcile(p,h),"conflict")
        h.update(basis="group")
        self.assertEqual(reconcile(p,h),"unsupported")


class ReviewBoundary(unittest.TestCase):
    def test_comparative_packets_blocked_by_engine(self):
        import json
        from pathlib import Path
        from portfolio_engine.paper.strategy import evaluate
        path=Path(__file__).resolve().parents[2]/"docs/portfolio/data/comparatives.jsonl"
        rows=list(map(json.loads,path.read_text().splitlines()))
        self.assertTrue(rows)
        for row in rows:
            with self.assertRaisesRegex(ValueError,"independent_industrial_review_required"):
                evaluate(row["ticker"],row["issuer_key"],{},row,None)
            p=row["primary"]
            if "previous_fcf_proxy" in p:
                self.assertEqual(p["previous_fcf_proxy"],p["previous_cfo"]+sum(p["previous_signed_purchases"].values()))
                self.assertEqual(p["signed_purchases"].keys(),p["previous_signed_purchases"].keys())
