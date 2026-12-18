import unittest
from io import BytesIO
from decimal import Decimal as D
from openpyxl import Workbook
from portfolio_engine.fundamentals.xlsx_extractor import extract_xlsx_metrics

def workbook_bytes():
    wb = Workbook(); ws = wb.active; ws.title = "Отчетность, млн руб."
    ws["A1"]="Показатель"; ws["B1"]="2024 год"; ws["C1"]="2023 год"
    ws["A2"]="Выручка"; ws["B2"]=1250.5; ws["C2"]=1100
    ws["A3"]="Чистая прибыль"; ws["B3"]="(25.4)"; ws["C3"]=40
    ws["A4"]="Итого активы"; ws["B4"]=9000
    out=BytesIO(); wb.save(out); wb.close(); return out.getvalue()

class XlsxExtractorTests(unittest.TestCase):
    def test_extracts_labelled_values_with_provenance(self):
        items=extract_xlsx_metrics(workbook_bytes()); self.assertEqual(len(items),5)
        self.assertEqual(items[0].metric,"revenue"); self.assertEqual(items[0].value,D("1250.5"))
        self.assertEqual(items[0].cell,"B2"); self.assertEqual(items[0].period_label,"2024")
        self.assertEqual(items[0].unit_hint,"million"); self.assertEqual(items[0].currency_hint,"RUB")
        revenue_2023=next(x for x in items if x.metric=="revenue" and x.cell=="C2")
        self.assertEqual(revenue_2023.value,D("1100")); self.assertEqual(revenue_2023.period_label,"2023")
    def test_parentheses_are_negative(self):
        item=next(x for x in extract_xlsx_metrics(workbook_bytes()) if x.metric=="net_income")
        self.assertEqual(item.value,D("-25.4"))
    def test_values_are_not_scaled(self):
        item=extract_xlsx_metrics(workbook_bytes())[0]; self.assertEqual(item.value,D("1250.5"))
    def test_rejects_empty_and_non_xlsx(self):
        for data in (b"",b"not-xlsx"):
            with self.assertRaises(ValueError): extract_xlsx_metrics(data)
    def test_size_limit(self):
        with self.assertRaisesRegex(ValueError,"size limit"): extract_xlsx_metrics(workbook_bytes(),max_bytes=10)
    def test_unknown_labels_not_guessed(self):
        wb=Workbook(); ws=wb.active; ws["A1"]="Рост бизнеса"; ws["B1"]=123
        out=BytesIO(); wb.save(out); wb.close(); self.assertEqual(extract_xlsx_metrics(out.getvalue()),())

if __name__=="__main__": unittest.main()