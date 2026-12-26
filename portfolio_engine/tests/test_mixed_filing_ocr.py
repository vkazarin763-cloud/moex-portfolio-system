from pathlib import Path
from unittest import TestCase
from unittest.mock import patch,Mock
from portfolio_engine.cashflows import reprocess

class MixedFilingOCR(TestCase):
    def test_native_audit_preserved_scanned_statement_reviewed(self):
        cache=Mock();cache.read.return_value=(b'raw',{'sha256':'a'*64,'url':'https://example.test'})
        task=dict(url='https://example.test',ticker='TEST',issuer='INN:1234567890',year=2025,months=12,lane='ocr',pdf_sha256='b'*64)
        audit=('Аудиторское заключение о консолидированной финансовой отчетности специального назначения. '
               'Основание для выражения нашего мнения с оговоркой. Международные стандарты финансовой отчетности. ')*2
        seen=[]
        def extract_rows(pages,year,months):
            seen.append(list(pages))
            return ({'cfo':{'value':1},'cash_capex':{'value':2}} if 'SCANNED FULL STATEMENT' in pages else {}),[]
        with patch.object(reprocess,'pdf_pages',return_value=('b'*64,[audit,'',''])),patch.object(reprocess,'ocr_report',return_value={'headers':{1:'BAD OCR',2:'header'},'pages':{2:'SCANNED FULL STATEMENT'}}) as ocr,patch.object(reprocess,'extract_rows',side_effect=extract_rows),patch.object(reprocess,'identity',return_value={'alias':'test'}):
            r=reprocess.examine(task,cache,{'INN:1234567890':{'test'}},Path('/tmp/model'))
        self.assertEqual(seen[-1][0],audit);self.assertEqual(seen[-1][1],'SCANNED FULL STATEMENT')
        ocr.assert_called_once()
        self.assertIn('special-purpose reporting scope',r['issues'])
        self.assertIn('audit qualification observed',r['issues'])
        self.assertIn('OCR requires independent review',r['issues'])
        self.assertFalse(r['approved']);self.assertFalse(r['eligible'])
    def test_native_complete_does_not_repeat_ocr(self):
        cache=Mock();cache.read.return_value=(b'raw',{'sha256':'a'*64})
        task=dict(url='https://example.test',ticker='TEST',issuer='INN:1234567890',year=2025,months=12,lane='ocr',pdf_sha256='b'*64)
        vals={'cfo':{'value':1},'cash_capex':{'value':2}}
        with patch.object(reprocess,'pdf_pages',return_value=('b'*64,['МСФО native'])),patch.object(reprocess,'ocr_report') as ocr,patch.object(reprocess,'extract_rows',return_value=(vals,[])),patch.object(reprocess,'identity',return_value={'alias':'test'}):
            r=reprocess.examine(task,cache,{'INN:1234567890':{'test'}},Path('/tmp/model'))
        ocr.assert_not_called();self.assertEqual(r['observations'],vals)
