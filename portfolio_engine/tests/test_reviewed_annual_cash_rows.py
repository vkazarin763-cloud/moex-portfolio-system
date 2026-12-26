import unittest
from pathlib import Path
from portfolio_engine.cashflows import reviewed_annual_cash_rows as r

GMKN_HEADER='''ГОРНО-МЕТАЛЛУРГИЧЕСКАЯ КОМПАНИЯ «НОРИЛЬСКИЙ НИКЕЛЬ»
РАСКРЫВАЕМЫЙ КОНСОЛИДИРОВАННЫЙ ОТЧЕТ О ДВИЖЕНИИ ДЕНЕЖНЫХ СРЕДСТВ
ЗА ГОДЫ, ЗАКОНЧИВШИЕСЯ 31 ДЕКАБРЯ 2025, 2024 И 2023
в миллионах российских рублей
   чания    2025      2024      2023
'''
GMKN_ROWS='''Денежные средства, полученные от
 операционной деятельности  527 310  445 563  594 712
Налог на прибыль уплаченный    (29 543)  (31 429)  (99 348)
Денежные средства, полученные от
 операционной деятельности, нетто  497 767  414 134  495 364
Приобретение основных средств  14  (212 279)  (222 745)  (253 442)
Приобретение нематериальных активов  (4 816)  (4 948)  (4 374)
'''
UWGN_HEADER='''«ОБЪЕДИНЕННАЯ ВАГОННАЯ КОМПАНИЯ»
КОНСОЛИДИРОВАННЫЙ ОТЧЕТ О ДВИЖЕНИИ ДЕНЕЖНЫХ СРЕДСТВ СПЕЦИАЛЬНОГО НАЗНАЧЕНИЯ
ЗА ГОД, ЗАКОНЧИВШИЙСЯ 31 ДЕКАБРЯ 2025 ГОДА
(в миллионах российских рублей)
2024 год
2025 год
'''
UWGN_ROWS='''Денежные средства, полученные от операционной деятельности 2697 17221
Возврат налога на прибыль 30 243
Возврат НДС 6522 -
Налог на прибыль уплаченный (5445) (7763)
Финансовые расходы уплаченные (145) (2506)
Чистые денежные средства, полученные от операционной деятельности 3659 7195
Выплаты в связи с приобретением основных средств и прочих внеоборотных
активов (2574) (857)
Приобретение нематериальных активов (223) (402)
'''
UWGN_FIN='Погашение обязательств по аренде (Примечание 15) (130) (156)'

class ReviewedAnnualCashRows(unittest.TestCase):
    def test_exact_three_columns_and_cash_arithmetic(self):
        v,c=r.gmkn_page(GMKN_HEADER+GMKN_ROWS)
        self.assertEqual(v['cfo']['value'],497767)
        self.assertEqual(v['cash_capex']['value'],217095)
        self.assertEqual(v['fcf_proxy']['value'],280672)
        self.assertEqual(c['years'],[2025,2024,2023])
    def test_wrong_year_order_or_tax_stops(self):
        with self.assertRaises(ValueError):r.gmkn_page(GMKN_HEADER.replace('2025      2024      2023','2024      2025      2023')+GMKN_ROWS)
        with self.assertRaises(ValueError):r.gmkn_page(GMKN_HEADER+GMKN_ROWS.replace('497 767','497 768'))
    def test_special_purpose_cash_rows(self):
        v=r.uwgn_pages(UWGN_HEADER+UWGN_ROWS,UWGN_HEADER+UWGN_FIN)
        self.assertEqual(v['cfo']['value'],3659)
        self.assertEqual(v['cash_capex']['value'],2797)
        self.assertEqual(v['fcf_proxy']['value'],862)
        self.assertEqual(v['after_purchases_and_lease_principal']['value'],732)
        self.assertNotIn('ppe',v)
        self.assertEqual(r.uwgn_pages(UWGN_HEADER+UWGN_ROWS.replace('17221','27221'),UWGN_HEADER+UWGN_FIN),v)
    def test_special_purpose_digit_or_sign_wrong(self):
        for rows in (UWGN_ROWS.replace('3659','3658'),UWGN_ROWS.replace('(2574)','2574')):
            with self.assertRaises(ValueError):r.uwgn_pages(UWGN_HEADER+rows,UWGN_HEADER+UWGN_FIN)
    def test_revision_and_other_sources(self):
        task=dict(ticker='UWGN',issuer='INN:7705522866',year=2025,months=12,url=r.SOURCES[r.UWGN][0],pdf_sha256=r.SOURCES[r.UWGN][2])
        with self.assertRaisesRegex(ValueError,'exact reviewed annual source revision'):r.review(task,b'x',[],Path('/tmp/model'))
        self.assertIsNone(r.review(dict(task,url='https://example.test/other.pdf'),b'x',[],Path('/tmp/model')))
